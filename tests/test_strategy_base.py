"""Tests for the strategy base classes."""

import json
import math
from collections import OrderedDict, UserDict
from datetime import date, datetime, time, timezone
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType
from typing import Any, cast

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.base import Position, Signal, Strategy, StrategyManager


class TestPosition:
    """Tests for Position dataclass."""

    def test_pnl_property(self) -> None:
        """Test Position.pnl returns sum of unrealized and realized PnL."""
        pos = Position(
            symbol="AAPL",
            quantity=100,
            avg_price=150.0,
            current_price=160.0,
            unrealized_pnl=1000.0,
            realized_pnl=500.0,
        )
        assert pos.pnl == 1500.0

    def test_pnl_property_zero(self) -> None:
        """Test Position.pnl returns 0 when both components are zero."""
        pos = Position(symbol="AAPL")
        assert pos.pnl == 0.0

    def test_pnl_property_negative_unrealized(self) -> None:
        """Test Position.pnl with negative unrealized PnL."""
        pos = Position(
            symbol="AAPL",
            unrealized_pnl=-200.0,
            realized_pnl=500.0,
        )
        assert pos.pnl == 300.0

    def test_market_value_property(self) -> None:
        """Test Position.market_value returns quantity times current price."""
        pos = Position(symbol="AAPL", quantity=100, current_price=160.0)
        assert pos.market_value == 16000.0

    def test_market_value_property_zero(self) -> None:
        """Test Position.market_value returns 0 when quantity is zero."""
        pos = Position(symbol="AAPL", quantity=0, current_price=160.0)
        assert pos.market_value == 0.0


class TestPositionPlainTypeCoercion:
    """Direct construction coerces finite Real fields to plain float.

    The sanitize-to-0.0 contract is preserved (never raises): booleans,
    non-Real values (Decimal/str/None/...), non-finite values, and oversized
    reals all become plain ``0.0``. ``Position.from_dict`` keeps its own
    lenient ``_finite`` conversion (numeric strings/Decimals) before
    construction, so that path is pinned separately below.
    """

    @staticmethod
    def _assert_all_plain_float(position: Position) -> None:
        assert type(position.quantity) is float
        assert type(position.avg_price) is float
        assert type(position.current_price) is float
        assert type(position.unrealized_pnl) is float
        assert type(position.realized_pnl) is float

    def test_numpy_and_fraction_fields_coerce_to_plain_float(self) -> None:
        """numpy/Fraction inputs are stored as plain floats, market value derived."""
        position = Position(
            symbol="AAPL",
            quantity=cast(float, np.int64(2)),
            avg_price=cast(float, np.float32(100.0)),
            current_price=Fraction(150, 1),  # type: ignore[arg-type]
            unrealized_pnl=np.float64(1000.0),
            realized_pnl=Fraction(500, 1),  # type: ignore[arg-type]
        )
        self._assert_all_plain_float(position)
        assert position.quantity == 2.0
        assert position.avg_price == 100.0
        assert position.current_price == 150.0
        assert position.unrealized_pnl == 1000.0
        assert position.realized_pnl == 500.0
        assert position.market_value == 300.0
        assert position.pnl == 1500.0

    def test_int_fields_coerce_to_plain_float(self) -> None:
        """Plain int inputs are stored as plain floats."""
        position = Position(
            symbol="AAPL",
            quantity=2,
            avg_price=100,
            current_price=150,
            unrealized_pnl=1000,
            realized_pnl=500,
        )
        self._assert_all_plain_float(position)
        assert (
            position.quantity,
            position.avg_price,
            position.current_price,
            position.unrealized_pnl,
            position.realized_pnl,
        ) == (2.0, 100.0, 150.0, 1000.0, 500.0)
        assert position.market_value == 300.0

    def test_json_serializable_and_round_trip(self) -> None:
        """to_dict of a numpy-typed position dumps to JSON and round-trips."""
        position = Position(
            symbol="AAPL",
            quantity=cast(float, np.int64(100)),
            avg_price=cast(float, np.float32(150.0)),
            current_price=Fraction(160, 1),  # type: ignore[arg-type]
            unrealized_pnl=1000.0,
            realized_pnl=500.0,
        )
        payload = json.dumps(position.to_dict())
        restored = Position.from_dict(json.loads(payload))
        self._assert_all_plain_float(restored)
        assert restored == position

    def test_short_and_zero_quantity_preserved(self) -> None:
        """Short market value stays negative; zero quantity yields 0.0."""
        short = Position(symbol="AAPL", quantity=-100, avg_price=100.0, current_price=150.0)
        self._assert_all_plain_float(short)
        assert short.market_value == -15000.0
        flat = Position(symbol="AAPL", quantity=0, avg_price=100.0, current_price=150.0)
        self._assert_all_plain_float(flat)
        assert flat.market_value == 0.0

    @pytest.mark.parametrize("oversized", [10**400, -(10**400), Fraction(10**400, 1)])
    @pytest.mark.parametrize(
        "field",
        ["quantity", "avg_price", "current_price", "unrealized_pnl", "realized_pnl"],
    )
    def test_oversized_field_sanitizes_to_zero(self, field: str, oversized: object) -> None:
        """An oversized field becomes plain 0.0 instead of OverflowError."""
        kwargs: dict[str, object] = {
            "symbol": "AAPL",
            "quantity": 2.0,
            "avg_price": 100.0,
            "current_price": 150.0,
            "unrealized_pnl": 0.0,
            "realized_pnl": 0.0,
        }
        kwargs[field] = oversized
        position = Position(**kwargs)  # type: ignore[arg-type]
        self._assert_all_plain_float(position)
        assert getattr(position, field) == 0.0

    @pytest.mark.parametrize(
        "field", ["quantity", "avg_price", "current_price", "unrealized_pnl", "realized_pnl"]
    )
    @pytest.mark.parametrize("bad", [True, False, np.bool_(True), np.bool_(False)])
    def test_bool_fields_sanitize_to_zero(self, field: str, bad: object) -> None:
        """bool/np.bool_ inputs sanitize to 0.0."""
        kwargs: dict[str, object] = {
            "symbol": "AAPL",
            "quantity": 2.0,
            "avg_price": 100.0,
            "current_price": 150.0,
            "unrealized_pnl": 0.0,
            "realized_pnl": 0.0,
        }
        kwargs[field] = bad
        position = Position(**kwargs)  # type: ignore[arg-type]
        self._assert_all_plain_float(position)
        assert getattr(position, field) == 0.0

    @pytest.mark.parametrize(
        "field", ["quantity", "avg_price", "current_price", "unrealized_pnl", "realized_pnl"]
    )
    @pytest.mark.parametrize(
        "bad",
        [Decimal(2), Decimal(100), "2", "100", "not-a-number", None, [1]],
    )
    def test_non_real_fields_sanitize_to_zero(self, field: str, bad: object) -> None:
        """Non-Real inputs sanitize to 0.0 instead of TypeError."""
        kwargs: dict[str, object] = {
            "symbol": "AAPL",
            "quantity": 2.0,
            "avg_price": 100.0,
            "current_price": 150.0,
            "unrealized_pnl": 0.0,
            "realized_pnl": 0.0,
        }
        kwargs[field] = bad
        position = Position(**kwargs)  # type: ignore[arg-type]
        self._assert_all_plain_float(position)
        assert getattr(position, field) == 0.0

    @pytest.mark.parametrize(
        "field", ["quantity", "avg_price", "current_price", "unrealized_pnl", "realized_pnl"]
    )
    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_fields_sanitize_to_zero(self, field: str, bad: float) -> None:
        """Non-finite inputs sanitize to 0.0 instead of propagating NaN/inf."""
        kwargs: dict[str, object] = {
            "symbol": "AAPL",
            "quantity": 2.0,
            "avg_price": 100.0,
            "current_price": 150.0,
            "unrealized_pnl": 0.0,
            "realized_pnl": 0.0,
        }
        kwargs[field] = bad
        position = Position(**kwargs)  # type: ignore[arg-type]
        self._assert_all_plain_float(position)
        assert getattr(position, field) == 0.0
        assert math.isfinite(position.market_value)
        assert math.isfinite(position.pnl)

    def test_from_dict_lenient_conversion_unchanged(self) -> None:
        """from_dict still converts numeric strings/Decimals before construction."""
        restored = Position.from_dict(
            {
                "symbol": "AAPL",
                "quantity": "100",
                "avg_price": "150.5",
                "current_price": Decimal(160),
            }
        )
        assert restored.quantity == 100.0
        assert restored.avg_price == 150.5
        assert restored.current_price == 160.0
        self._assert_all_plain_float(restored)

    def test_from_dict_sanitizes_non_finite(self) -> None:
        """from_dict keeps sanitizing non-finite values to 0.0."""
        restored = Position.from_dict(
            {
                "symbol": "AAPL",
                "quantity": float("nan"),
                "avg_price": float("inf"),
                "current_price": "not a number",
                "unrealized_pnl": None,
                "realized_pnl": float("-inf"),
            }
        )
        assert restored.quantity == 0.0
        assert restored.avg_price == 0.0
        assert restored.current_price == 0.0
        assert restored.unrealized_pnl == 0.0
        assert restored.realized_pnl == 0.0

    def test_to_position_from_plain_holding_unchanged(self) -> None:
        """Holding.to_position() on a plain holding yields a plain float Position."""
        from quant_trading.portfolio.portfolio import Holding

        holding = Holding(symbol="AAPL", quantity=100, avg_cost=100.0, current_price=150.0)
        position = holding.to_position()
        self._assert_all_plain_float(position)
        assert position.quantity == 100.0
        assert position.avg_price == 100.0
        assert position.current_price == 150.0
        assert position.market_value == 15000.0


class TestPositionPostMutationCoercion:
    """Post-construction mutation is sanitized on read/serialization.

    ``market_value``/``pnl`` coerce the raw stored fields through the same
    finite-float contract as construction (unusable values report ``0.0``,
    finite numpy/Fraction/int values report plain ``float``) without
    mutating the stored fields, and sanitize a non-finite computed result
    to ``0.0``. ``to_dict`` applies the same coercion per numeric field.
    """

    BAD_VALUES = (
        10**400,
        -(10**400),
        Fraction(10**400, 1),
        True,
        False,
        np.bool_(True),
        Decimal(100),
        "100",
        None,
        [1],
        float("nan"),
        float("inf"),
        float("-inf"),
    )

    NUMERIC_FIELDS = (
        "quantity",
        "avg_price",
        "current_price",
        "unrealized_pnl",
        "realized_pnl",
    )

    @staticmethod
    def _make() -> Position:
        return Position(
            symbol="AAPL",
            quantity=100.0,
            avg_price=150.0,
            current_price=160.0,
            unrealized_pnl=1000.0,
            realized_pnl=500.0,
        )

    @pytest.mark.parametrize("field", ["quantity", "current_price"])
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_market_value_unusable_factor_reports_zero(self, field: str, bad: object) -> None:
        """A bad quantity/current_price mutation gives plain 0.0 market value."""
        position = self._make()
        setattr(position, field, bad)
        assert position.market_value == 0.0
        assert type(position.market_value) is float
        assert getattr(position, field) is bad

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_avg_price_mutation_does_not_affect_reads(self, bad: object) -> None:
        """avg_price is unused by market_value/pnl, so reads are unchanged."""
        position = self._make()
        position.avg_price = bad  # type: ignore[assignment]
        assert position.market_value == 16000.0
        assert position.pnl == 1500.0
        assert position.avg_price is bad

    @pytest.mark.parametrize("field", ["unrealized_pnl", "realized_pnl"])
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_pnl_unusable_component_counts_as_zero(self, field: str, bad: object) -> None:
        """A bad PnL component counts as 0.0; the other component survives."""
        position = self._make()
        setattr(position, field, bad)
        expected = 500.0 if field == "unrealized_pnl" else 1000.0
        assert position.pnl == expected
        assert type(position.pnl) is float
        assert getattr(position, field) is bad

    @pytest.mark.parametrize("field", NUMERIC_FIELDS)
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_field_serializes_zero(self, field: str, bad: object) -> None:
        """to_dict emits plain 0.0 for a bad field and plain floats elsewhere."""
        position = self._make()
        setattr(position, field, bad)
        data = position.to_dict()
        assert data[field] == 0.0
        for name in self.NUMERIC_FIELDS:
            assert type(data[name]) is float
        json.dumps(data)
        assert getattr(position, field) is bad

    @pytest.mark.parametrize(
        "field,mutated,expected",
        [
            ("quantity", np.int64(100), 100.0),
            ("quantity", Fraction(100, 1), 100.0),
            ("quantity", 100, 100.0),
            ("avg_price", np.int64(150), 150.0),
            ("avg_price", Fraction(150, 1), 150.0),
            ("current_price", np.float32(160.0), 160.0),
            ("current_price", Fraction(160, 1), 160.0),
            ("unrealized_pnl", np.float64(1000.0), 1000.0),
            ("unrealized_pnl", Fraction(1000, 1), 1000.0),
            ("realized_pnl", np.int64(500), 500.0),
            ("realized_pnl", Fraction(500, 1), 500.0),
        ],
    )
    def test_finite_mutation_preserves_value_as_plain_float(
        self, field: str, mutated: object, expected: float
    ) -> None:
        """Finite mutations read/serialize as plain floats equal to the value."""
        position = self._make()
        setattr(position, field, mutated)
        assert position.market_value == 16000.0
        assert type(position.market_value) is float
        assert position.pnl == 1500.0
        assert type(position.pnl) is float
        data = position.to_dict()
        assert data[field] == expected
        assert type(data[field]) is float
        json.dumps(data)
        assert getattr(position, field) is mutated

    def test_overflow_computed_market_value_sanitizes_to_zero(self) -> None:
        """quantity*price overflowing to inf reports 0.0, not inf."""
        position = Position(symbol="AAPL", quantity=1e308, avg_price=100.0, current_price=1e308)
        assert position.market_value == 0.0
        assert type(position.market_value) is float

    def test_overflow_computed_pnl_sanitizes_to_zero(self) -> None:
        """A PnL sum overflowing to inf reports 0.0, not inf."""
        position = self._make()
        position.unrealized_pnl = 1e308
        position.realized_pnl = 1e308
        assert position.pnl == 0.0
        assert type(position.pnl) is float

    def test_to_dict_round_trip_after_bad_mutation(self) -> None:
        """A bad-mutated position round-trips with that field as 0.0."""
        position = self._make()
        position.quantity = 10**400
        restored = Position.from_dict(json.loads(json.dumps(position.to_dict())))
        assert restored.quantity == 0.0
        assert restored.avg_price == 150.0
        assert restored.current_price == 160.0
        assert restored.unrealized_pnl == 1000.0
        assert restored.realized_pnl == 500.0
        assert type(restored.quantity) is float

    def test_to_position_from_mutated_holding_no_leak(self) -> None:
        """Holding.to_position() on a bad-mutated holding sanitizes via Position."""
        from quant_trading.portfolio.portfolio import Holding

        holding = Holding(symbol="AAPL", quantity=100.0, avg_cost=150.0, current_price=160.0)
        holding.quantity = "100"  # type: ignore[assignment]
        position = holding.to_position()
        assert position.quantity == 0.0
        assert type(position.quantity) is float
        assert position.market_value == 0.0
        json.dumps(position.to_dict())


class TestSignal:
    """Tests for the Signal dataclass."""

    def test_timestamp_defaults_to_now(self) -> None:
        """A signal created without a timestamp gets the current time."""
        signal = Signal(symbol="AAPL", action="buy", price=150.0)
        assert signal.timestamp is not None

    def test_explicit_timestamp_is_preserved(self) -> None:
        """An explicitly given timestamp is not overridden by __post_init__."""
        fixed = datetime(2024, 1, 1, 12, 0, 0)
        signal = Signal(symbol="AAPL", action="buy", price=150.0, timestamp=fixed)
        assert signal.timestamp == fixed


class TestSignalPlainTypeCoercion:
    """Direct construction coerces strength/price to plain float.

    The sanitize-to-0.0 contract is preserved (never raises): booleans,
    non-Real values (Decimal/str/None/...), non-finite values, and oversized
    reals all become plain ``0.0``. ``price=None`` is preserved as ``None``
    (only a non-None unusable price takes the fallback). ``Signal.from_dict``
    keeps its own lenient ``_finite`` conversion (numeric strings/Decimals
    parsed, non-finite → defaults) before construction, so that path is pinned
    separately below. The class default for omitted strength remains 1.0.
    """

    @staticmethod
    def _assert_plain_floats(signal: Signal) -> None:
        assert type(signal.strength) is float
        if signal.price is not None:
            assert type(signal.price) is float

    def test_numpy_and_fraction_strength_price_coerce_to_plain_float(self) -> None:
        """numpy/Fraction inputs are stored as plain floats."""
        signal = Signal(
            symbol="AAPL",
            action="buy",
            strength=cast(float, np.int64(2)),
            price=Fraction(150, 1),  # type: ignore[arg-type]
        )
        self._assert_plain_floats(signal)
        assert signal.strength == 2.0
        assert signal.price == 150.0

    def test_int_strength_price_coerce_to_plain_float(self) -> None:
        """Plain int inputs are stored as plain floats."""
        signal = Signal(symbol="AAPL", action="buy", strength=2, price=150)
        self._assert_plain_floats(signal)
        assert signal.strength == 2.0
        assert signal.price == 150.0

    def test_json_serializable_and_round_trip(self) -> None:
        """to_dict of a numpy-typed signal dumps to JSON and round-trips."""
        signal = Signal(
            symbol="AAPL",
            action="buy",
            strength=cast(float, np.float32(0.75)),
            price=cast(float, np.int64(150)),
        )
        payload = json.dumps(signal.to_dict())
        restored = Signal.from_dict(json.loads(payload))
        self._assert_plain_floats(restored)
        assert restored.strength == 0.75
        assert restored.price == 150.0

    def test_omitted_strength_defaults_to_one(self) -> None:
        """Omitted strength defaults to 1.0 as a plain float."""
        signal = Signal(symbol="AAPL", action="buy", price=150.0)
        assert signal.strength == 1.0
        assert type(signal.strength) is float

    def test_price_none_preserved(self) -> None:
        """price=None is preserved as None."""
        signal = Signal(symbol="AAPL", action="buy", price=None)
        assert signal.price is None
        signal2 = Signal(symbol="AAPL", action="buy")
        assert signal2.price is None

    @pytest.mark.parametrize("oversized", [10**400, -(10**400), Fraction(10**400, 1)])
    @pytest.mark.parametrize("field", ["strength", "price"])
    def test_oversized_field_sanitizes_to_zero(self, field: str, oversized: object) -> None:
        """An oversized field becomes plain 0.0 instead of OverflowError."""
        kwargs: dict[str, object] = {
            "symbol": "AAPL",
            "action": "buy",
            "strength": 0.5,
            "price": 150.0,
        }
        kwargs[field] = oversized
        signal = Signal(**kwargs)  # type: ignore[arg-type]
        self._assert_plain_floats(signal)
        assert getattr(signal, field) == 0.0

    @pytest.mark.parametrize("field", ["strength", "price"])
    @pytest.mark.parametrize("bad", [True, False, np.bool_(True), np.bool_(False)])
    def test_bool_fields_sanitize_to_zero(self, field: str, bad: object) -> None:
        """bool/np.bool_ inputs sanitize to 0.0."""
        kwargs: dict[str, object] = {
            "symbol": "AAPL",
            "action": "buy",
            "strength": 0.5,
            "price": 150.0,
        }
        kwargs[field] = bad
        signal = Signal(**kwargs)  # type: ignore[arg-type]
        self._assert_plain_floats(signal)
        assert getattr(signal, field) == 0.0

    @pytest.mark.parametrize("field", ["strength", "price"])
    @pytest.mark.parametrize(
        "bad",
        [Decimal(2), Decimal(150), "2", "150", "not-a-number", [1]],
    )
    def test_non_real_fields_sanitize_to_zero(self, field: str, bad: object) -> None:
        """Non-Real inputs sanitize to 0.0 instead of TypeError."""
        kwargs: dict[str, object] = {
            "symbol": "AAPL",
            "action": "buy",
            "strength": 0.5,
            "price": 150.0,
        }
        kwargs[field] = bad
        signal = Signal(**kwargs)  # type: ignore[arg-type]
        self._assert_plain_floats(signal)
        assert getattr(signal, field) == 0.0

    def test_none_strength_sanitizes_to_zero(self) -> None:
        """None strength sanitizes to 0.0."""
        signal = Signal(symbol="AAPL", action="buy", strength=None, price=150.0)  # type: ignore[arg-type]
        self._assert_plain_floats(signal)
        assert signal.strength == 0.0

    def test_none_price_preserved(self) -> None:
        """None price is preserved as None (not sanitized)."""
        signal = Signal(symbol="AAPL", action="buy", strength=0.5, price=None)
        assert signal.price is None
        self._assert_plain_floats(signal)

    @pytest.mark.parametrize("field", ["strength", "price"])
    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_fields_sanitize_to_zero(self, field: str, bad: float) -> None:
        """Non-finite inputs sanitize to 0.0 instead of propagating NaN/inf."""
        kwargs: dict[str, object] = {
            "symbol": "AAPL",
            "action": "buy",
            "strength": 0.5,
            "price": 150.0,
        }
        kwargs[field] = bad
        signal = Signal(**kwargs)  # type: ignore[arg-type]
        self._assert_plain_floats(signal)
        assert getattr(signal, field) == 0.0

    def test_from_dict_lenient_conversion_unchanged(self) -> None:
        """from_dict still converts numeric strings/Decimals before construction."""
        restored = Signal.from_dict(
            {
                "symbol": "AAPL",
                "action": "buy",
                "strength": "0.75",
                "price": Decimal("150.5"),
            }
        )
        assert restored.strength == 0.75
        assert restored.price == 150.5
        self._assert_plain_floats(restored)

    def test_from_dict_sanitizes_non_finite(self) -> None:
        """from_dict keeps sanitizing non-finite values to their defaults."""
        restored = Signal.from_dict(
            {
                "symbol": "AAPL",
                "action": "buy",
                "strength": float("nan"),
                "price": float("inf"),
            }
        )
        assert restored.strength == 1.0
        assert restored.price == 0.0
        self._assert_plain_floats(restored)

    def test_from_dict_keeps_missing_price_none(self) -> None:
        """A missing price in from_dict stays None."""
        restored = Signal.from_dict({"symbol": "AAPL", "action": "buy"})
        assert restored.price is None
        assert restored.strength == 1.0
        self._assert_plain_floats(restored)


class TestSignalPostMutationCoercion:
    """Post-construction mutation is sanitized at serialization time.

    ``to_dict`` coerces the raw stored ``strength``/``price`` through the
    same finite-float contract as construction (unusable → plain ``0.0``;
    finite numpy/Fraction/int → plain ``float`` equal to the mutated value)
    without mutating the stored fields. A mutated ``price=None`` stays
    ``None`` (only a non-``None`` unusable price takes the fallback). The
    lenient ``from_dict`` path is unchanged.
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
        "0.5",
        [1],
        float("nan"),
        float("inf"),
        float("-inf"),
    )

    @staticmethod
    def _make() -> Signal:
        return Signal(symbol="AAPL", action="buy", strength=0.5, price=150.0)

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_strength_serializes_zero(self, bad: object) -> None:
        """to_dict emits plain 0.0 for a bad strength and keeps the price."""
        signal = self._make()
        signal.strength = bad  # type: ignore[assignment]
        data = signal.to_dict()
        assert data["strength"] == 0.0
        assert type(data["strength"]) is float
        assert data["price"] == 150.0
        assert type(data["price"]) is float
        json.dumps(data)
        assert signal.strength is bad

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_price_serializes_zero(self, bad: object) -> None:
        """to_dict emits plain 0.0 for a bad price and keeps the strength."""
        signal = self._make()
        signal.price = bad  # type: ignore[assignment]
        data = signal.to_dict()
        assert data["price"] == 0.0
        assert type(data["price"]) is float
        assert data["strength"] == 0.5
        assert type(data["strength"]) is float
        json.dumps(data)
        assert signal.price is bad

    @pytest.mark.parametrize("bad", [None])
    def test_to_dict_none_strength_serializes_zero_and_none_price_stays_none(
        self, bad: object
    ) -> None:
        """None strength → 0.0, but a None price is preserved as None."""
        signal = self._make()
        signal.strength = bad  # type: ignore[assignment]
        signal.price = bad  # type: ignore[assignment]
        data = signal.to_dict()
        assert data["strength"] == 0.0
        assert type(data["strength"]) is float
        assert data["price"] is None
        json.dumps(data)
        assert signal.strength is None
        assert signal.price is None

    @pytest.mark.parametrize(
        "field,mutated,expected",
        [
            ("strength", np.int64(1), 1.0),
            ("strength", np.float32(0.25), 0.25),
            ("strength", Fraction(1, 2), 0.5),
            ("strength", 1, 1.0),
            ("price", np.int64(150), 150.0),
            ("price", np.float64(150.0), 150.0),
            ("price", Fraction(150, 1), 150.0),
            ("price", 150, 150.0),
        ],
    )
    def test_finite_mutation_preserves_value_as_plain_float(
        self, field: str, mutated: object, expected: float
    ) -> None:
        """Finite mutations serialize as plain floats equal to the value."""
        signal = self._make()
        setattr(signal, field, mutated)
        data = signal.to_dict()
        assert data[field] == expected
        assert type(data[field]) is float
        json.dumps(data)
        assert getattr(signal, field) is mutated

    def test_to_dict_round_trip_after_bad_mutation(self) -> None:
        """A bad-mutated signal round-trips with that field as 0.0."""
        signal = self._make()
        signal.strength = 10**400
        signal.price = "150"  # type: ignore[assignment]
        restored = Signal.from_dict(json.loads(json.dumps(signal.to_dict())))
        assert restored.strength == 0.0
        assert restored.price == 0.0
        assert type(restored.strength) is float
        assert type(restored.price) is float

    def test_to_dict_round_trip_after_none_price_mutation(self) -> None:
        """A price mutated to None round-trips as None (=missing price)."""
        signal = self._make()
        signal.price = None
        restored = Signal.from_dict(json.loads(json.dumps(signal.to_dict())))
        assert restored.price is None
        assert restored.strength == 0.5

    def test_constructed_state_unchanged(self) -> None:
        """A cleanly constructed signal serializes exactly as before."""
        signal = self._make()
        data = signal.to_dict()
        assert data["strength"] == 0.5
        assert data["price"] == 150.0
        assert data["symbol"] == "AAPL"
        assert data["action"] == "buy"


class TestSignalTimestampMetadataPostMutationCoercion:
    """Post-construction mutation of ``timestamp``/``metadata`` is sanitized.

    ``to_dict`` serializes a ``datetime`` timestamp as its ISO string and a
    ``None`` timestamp as ``None``; every other timestamp value (including a
    numeric/string encoding, which is never parsed, and a plain ``date`` or
    ``time``) serializes as ``None``. A ``Mapping`` metadata serializes as a
    shallow ``dict`` copy; every other metadata value serializes as ``{}``
    (the constructor default). Stored fields are never mutated, and values
    *inside* a metadata mapping are passed through shallowly, unsanitized.
    """

    BAD_TIMESTAMPS = (
        "2024-01-01T12:00:00",
        Decimal(5),
        123,
        1.5,
        True,
        [1],
        {"iso": "2024-01-01T12:00:00"},
        date(2024, 1, 1),
        time(12, 0, 0),
    )

    BAD_METADATA = (
        None,
        [("k", "v")],
        "x",
        123,
        True,
        Decimal(5),
        {("k", "v")},
    )

    @staticmethod
    def _make() -> Signal:
        return Signal(
            symbol="AAPL",
            action="buy",
            strength=0.5,
            price=150.0,
            timestamp=datetime(2024, 1, 1, 12, 0, 0),
            metadata={"key": "value"},
        )

    @pytest.mark.parametrize("bad", BAD_TIMESTAMPS)
    def test_to_dict_unusable_timestamp_serializes_none(self, bad: object) -> None:
        """To_dict emits None for a non-datetime timestamp, without leaking."""
        signal = self._make()
        signal.timestamp = bad  # type: ignore[assignment]
        data = signal.to_dict()
        assert data["timestamp"] is None
        assert data["metadata"] == {"key": "value"}
        json.dumps(data)
        assert signal.timestamp is bad

    def test_to_dict_none_timestamp_stays_none(self) -> None:
        """A timestamp mutated to None serializes as None, as constructed."""
        signal = self._make()
        signal.timestamp = None
        data = signal.to_dict()
        assert data["timestamp"] is None
        json.dumps(data)
        assert signal.timestamp is None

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
    def test_to_dict_datetime_timestamp_serializes_iso(
        self, mutated: object, expected: str
    ) -> None:
        """A mutated real datetime serializes as its ISO string, as before."""
        signal = self._make()
        signal.timestamp = mutated  # type: ignore[assignment]
        data = signal.to_dict()
        assert data["timestamp"] == expected
        json.dumps(data)
        assert signal.timestamp is mutated

    def test_to_dict_broken_isoformat_timestamp_serializes_none(self) -> None:
        """A datetime whose isoformat() fails serializes as None, no leak."""

        class BrokenTimestamp(datetime):
            def isoformat(self, *args: object, **kwargs: object) -> str:
                raise RuntimeError("boom")

        signal = self._make()
        mutated = BrokenTimestamp(2024, 1, 1, 12, 0, 0)
        signal.timestamp = mutated
        data = signal.to_dict()
        assert data["timestamp"] is None
        json.dumps(data)
        assert signal.timestamp is mutated

    @pytest.mark.parametrize("bad", BAD_METADATA)
    def test_to_dict_unusable_metadata_serializes_empty(self, bad: object) -> None:
        """To_dict emits {} for a non-Mapping metadata, without leaking."""
        signal = self._make()
        signal.metadata = bad  # type: ignore[assignment]
        data = signal.to_dict()
        assert data["metadata"] == {}
        assert type(data["metadata"]) is dict
        assert data["timestamp"] == "2024-01-01T12:00:00"
        json.dumps(data)
        assert signal.metadata is bad

    @pytest.mark.parametrize(
        "mutated",
        [
            {"key": "value", "nested": [1, 2]},
            OrderedDict([("key", "value"), ("nested", [1, 2])]),
            UserDict({"key": "value", "nested": [1, 2]}),
            MappingProxyType({"key": "value", "nested": [1, 2]}),
        ],
    )
    def test_to_dict_mapping_metadata_serializes_shallow_copy(self, mutated: object) -> None:
        """A mutated Mapping metadata serializes as a shallow plain-dict copy."""
        signal = self._make()
        signal.metadata = mutated  # type: ignore[assignment]
        data = signal.to_dict()
        assert data["metadata"] == {"key": "value", "nested": [1, 2]}
        assert type(data["metadata"]) is dict
        assert data["metadata"] is not mutated
        # Shallow: nested values are shared, top level is a copy.
        assert data["metadata"]["nested"] is signal.metadata["nested"]
        data["metadata"]["mutated"] = True
        assert "mutated" not in signal.metadata
        json.dumps(data)
        assert signal.metadata is mutated

    def test_to_dict_broken_mapping_metadata_serializes_empty(self) -> None:
        """A Mapping whose iteration fails serializes as {}, no leak."""

        class BrokenMapping(UserDict):
            def keys(self):
                raise RuntimeError("boom")

        signal = self._make()
        mutated = BrokenMapping({"key": "value"})
        signal.metadata = mutated  # type: ignore[assignment]
        data = signal.to_dict()
        assert data["metadata"] == {}
        assert type(data["metadata"]) is dict
        json.dumps(data)
        assert signal.metadata is mutated

    def test_to_dict_metadata_values_are_not_deep_sanitized(self) -> None:
        """Values inside a metadata mapping pass through shallowly (scope)."""
        signal = self._make()
        sentinel = Decimal(5)
        signal.metadata = {"key": sentinel}
        data = signal.to_dict()
        assert data["metadata"]["key"] is sentinel
        assert signal.metadata == {"key": sentinel}

    def test_constructed_state_unchanged(self) -> None:
        """A cleanly constructed signal serializes exactly as before."""
        signal = self._make()
        data = signal.to_dict()
        assert data == {
            "symbol": "AAPL",
            "action": "buy",
            "strength": 0.5,
            "price": 150.0,
            "timestamp": "2024-01-01T12:00:00",
            "metadata": {"key": "value"},
        }
        json.dumps(data)
        restored = Signal.from_dict(signal.to_dict())
        assert restored == signal

    def test_round_trip_after_bad_timestamp_and_metadata_mutation(self) -> None:
        """Bad-mutated timestamp/metadata round-trip as epoch timestamp/{}."""
        signal = self._make()
        signal.timestamp = "2024-01-01T12:00:00"  # type: ignore[assignment]
        signal.metadata = [("key", "value")]  # type: ignore[assignment]
        restored = Signal.from_dict(json.loads(json.dumps(signal.to_dict())))
        assert restored.timestamp == datetime(1970, 1, 1)
        assert restored.metadata == {}


class TestSignalSymbolActionPostMutationCoercion:
    """Post-construction mutation of ``symbol``/``action`` is sanitized.

    ``to_dict`` passes a ``str`` ``symbol``/``action`` through unchanged and
    serializes every other value as the ``from_dict`` default (``""`` for
    ``symbol``, ``"hold"`` for ``action``). No enum validation is applied to
    a string ``action``. Stored fields are never mutated.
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
    def _make() -> Signal:
        return Signal(
            symbol="AAPL",
            action="buy",
            strength=0.5,
            price=150.0,
            timestamp=datetime(2024, 1, 1, 12, 0, 0),
            metadata={"key": "value"},
        )

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_symbol_serializes_empty(self, bad: object) -> None:
        """To_dict emits "" for a non-str symbol, without leaking."""
        signal = self._make()
        signal.symbol = bad  # type: ignore[assignment]
        data = signal.to_dict()
        assert data["symbol"] == ""
        assert type(data["symbol"]) is str
        assert data["action"] == "buy"
        json.dumps(data)
        assert signal.symbol is bad

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_action_serializes_hold(self, bad: object) -> None:
        """To_dict emits "hold" for a non-str action, without leaking."""
        signal = self._make()
        signal.action = bad  # type: ignore[assignment]
        data = signal.to_dict()
        assert data["action"] == "hold"
        assert type(data["action"]) is str
        assert data["symbol"] == "AAPL"
        json.dumps(data)
        assert signal.action is bad

    def test_to_dict_unusable_symbol_and_action_serialize_defaults(self) -> None:
        """Both fields bad at once serialize as ""/"hold", stored untouched."""
        signal = self._make()
        symbol_bad = 123
        action_bad: object = None
        signal.symbol = symbol_bad  # type: ignore[assignment]
        signal.action = action_bad  # type: ignore[assignment]
        data = signal.to_dict()
        assert data["symbol"] == ""
        assert data["action"] == "hold"
        json.dumps(data)
        assert signal.symbol is symbol_bad
        assert signal.action is action_bad

    @pytest.mark.parametrize(
        "mutated_symbol,mutated_action",
        [
            ("MSFT", "sell"),
            ("", "hold"),
            ("AAPL", "bogus"),
            ("AAPL", ""),
            (np.str_("MSFT"), np.str_("short")),
        ],
    )
    def test_to_dict_string_symbol_and_action_pass_through(
        self, mutated_symbol: object, mutated_action: object
    ) -> None:
        """Any str symbol/action passes through unchanged (no enum check)."""
        signal = self._make()
        signal.symbol = mutated_symbol  # type: ignore[assignment]
        signal.action = mutated_action  # type: ignore[assignment]
        data = signal.to_dict()
        assert data["symbol"] == mutated_symbol
        assert data["action"] == mutated_action
        assert isinstance(data["symbol"], str)
        assert isinstance(data["action"], str)
        json.dumps(data)
        assert signal.symbol is mutated_symbol
        assert signal.action is mutated_action

    def test_constructed_state_unchanged(self) -> None:
        """A cleanly constructed signal serializes exactly as before."""
        signal = self._make()
        data = signal.to_dict()
        assert data == {
            "symbol": "AAPL",
            "action": "buy",
            "strength": 0.5,
            "price": 150.0,
            "timestamp": "2024-01-01T12:00:00",
            "metadata": {"key": "value"},
        }
        json.dumps(data)
        restored = Signal.from_dict(signal.to_dict())
        assert restored == signal

    def test_round_trip_after_bad_symbol_and_action_mutation(self) -> None:
        """Bad-mutated symbol/action round-trip as ""/"hold"."""
        signal = self._make()
        signal.symbol = Decimal(5)  # type: ignore[assignment]
        signal.action = [1]  # type: ignore[assignment]
        restored = Signal.from_dict(json.loads(json.dumps(signal.to_dict())))
        assert restored.symbol == ""
        assert restored.action == "hold"


class TestPositionSymbolPostMutationCoercion:
    """Post-construction mutation of ``symbol`` is sanitized.

    ``to_dict`` passes a ``str`` ``symbol`` through unchanged and serializes
    every other value as the ``from_dict`` default ``""``. The stored field
    is never mutated.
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
    def _make() -> Position:
        return Position(
            symbol="AAPL",
            quantity=100,
            avg_price=150.0,
            current_price=160.0,
            unrealized_pnl=1000.0,
            realized_pnl=500.0,
        )

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_symbol_serializes_empty(self, bad: object) -> None:
        """To_dict emits "" for a non-str symbol, without leaking."""
        pos = self._make()
        pos.symbol = bad  # type: ignore[assignment]
        data = pos.to_dict()
        assert data["symbol"] == ""
        assert type(data["symbol"]) is str
        assert data["quantity"] == 100.0
        assert data["avg_price"] == 150.0
        json.dumps(data)
        assert pos.symbol is bad

    @pytest.mark.parametrize("mutated", ["MSFT", "", np.str_("MSFT")])
    def test_to_dict_string_symbol_passes_through(self, mutated: object) -> None:
        """Any str symbol passes through unchanged."""
        pos = self._make()
        pos.symbol = mutated  # type: ignore[assignment]
        data = pos.to_dict()
        assert data["symbol"] == mutated
        assert isinstance(data["symbol"], str)
        json.dumps(data)
        assert pos.symbol is mutated

    def test_constructed_state_unchanged(self) -> None:
        """A cleanly constructed position serializes exactly as before."""
        pos = self._make()
        data = pos.to_dict()
        assert data == {
            "symbol": "AAPL",
            "quantity": 100.0,
            "avg_price": 150.0,
            "current_price": 160.0,
            "unrealized_pnl": 1000.0,
            "realized_pnl": 500.0,
        }
        json.dumps(data)
        restored = Position.from_dict(pos.to_dict())
        assert restored == pos

    def test_round_trip_after_bad_symbol_mutation(self) -> None:
        """A bad-mutated symbol round-trips as ""."""
        pos = self._make()
        pos.symbol = Decimal(5)  # type: ignore[assignment]
        restored = Position.from_dict(json.loads(json.dumps(pos.to_dict())))
        assert restored.symbol == ""


class TestPositionSerialization:
    """Tests for Position.to_dict/from_dict serialization."""

    def test_to_dict_exposes_all_fields(self) -> None:
        pos = Position(
            symbol="AAPL",
            quantity=100,
            avg_price=150.0,
            current_price=160.0,
            unrealized_pnl=1000.0,
            realized_pnl=500.0,
        )
        assert pos.to_dict() == {
            "symbol": "AAPL",
            "quantity": 100,
            "avg_price": 150.0,
            "current_price": 160.0,
            "unrealized_pnl": 1000.0,
            "realized_pnl": 500.0,
        }

    def test_to_dict_defaults(self) -> None:
        pos = Position(symbol="MSFT")
        assert pos.to_dict() == {
            "symbol": "MSFT",
            "quantity": 0.0,
            "avg_price": 0.0,
            "current_price": 0.0,
            "unrealized_pnl": 0.0,
            "realized_pnl": 0.0,
        }

    def test_from_dict_round_trips(self) -> None:
        pos = Position("AAPL", 100, 150.0, 160.0, 1000.0, 500.0)
        assert Position.from_dict(pos.to_dict()) == pos

    def test_from_dict_json_round_trip(self) -> None:
        import json

        pos = Position("AAPL", 100, 150.0, 160.0)
        decoded = json.loads(json.dumps(pos.to_dict()))
        restored = Position.from_dict(decoded)
        assert restored == pos

    def test_from_dict_defaults_missing_keys(self) -> None:
        restored = Position.from_dict({})
        assert restored == Position(symbol="")

    def test_from_dict_ignores_extra_keys(self) -> None:
        data = Position("AAPL", 10, 100.0).to_dict()
        data["unknown"] = 123
        restored = Position.from_dict(data)
        assert restored == Position("AAPL", 10, 100.0)

    @pytest.mark.parametrize(
        "field,value",
        [
            ("quantity", float("nan")),
            ("quantity", float("inf")),
            ("quantity", float("-inf")),
            ("quantity", "not a number"),
            ("quantity", None),
            ("avg_price", float("nan")),
            ("current_price", "not a number"),
            ("unrealized_pnl", None),
            ("realized_pnl", float("inf")),
        ],
    )
    def test_from_dict_sanitizes_non_finite_numeric_fields(self, field, value):
        """Non-finite and non-numeric position fields fall back to 0.0."""
        data = {"symbol": "AAPL", "quantity": 10.0, "avg_price": 100.0}
        data[field] = value
        restored = Position.from_dict(data)
        assert getattr(restored, field) == 0.0
        for name in (
            "quantity",
            "avg_price",
            "current_price",
            "unrealized_pnl",
            "realized_pnl",
        ):
            assert math.isfinite(
                getattr(restored, name)
            ), f"{name} is not finite: {getattr(restored, name)!r}"


class TestSignalSerialization:
    """Tests for Signal.to_dict/from_dict serialization."""

    def test_to_dict_exposes_all_fields(self) -> None:
        ts = datetime(2024, 1, 1, 12, 0, 0)
        signal = Signal(
            symbol="AAPL",
            action="buy",
            strength=0.5,
            price=150.0,
            timestamp=ts,
            metadata={"key": "value"},
        )
        assert signal.to_dict() == {
            "symbol": "AAPL",
            "action": "buy",
            "strength": 0.5,
            "price": 150.0,
            "timestamp": "2024-01-01T12:00:00",
            "metadata": {"key": "value"},
        }

    def test_to_dict_serializes_timestamp_as_iso_string(self) -> None:
        """A signal created without a timestamp serializes it as an ISO string."""
        signal = Signal(symbol="AAPL", action="hold")
        d = signal.to_dict()
        assert d["timestamp"] is not None
        assert d["metadata"] == {}
        assert datetime.fromisoformat(d["timestamp"]) == signal.timestamp

    def test_to_dict_metadata_is_copied(self) -> None:
        metadata = {"key": "value"}
        signal = Signal(symbol="AAPL", action="buy", metadata=metadata)
        d = signal.to_dict()
        assert d["metadata"] == metadata
        d["metadata"]["mutated"] = True
        assert signal.metadata == {"key": "value"}

    def test_from_dict_round_trips(self) -> None:
        ts = datetime(2024, 1, 1, 12, 0, 0)
        signal = Signal("AAPL", "sell", 0.25, 150.0, ts, {"k": "v"})
        assert Signal.from_dict(signal.to_dict()) == signal

    def test_from_dict_json_round_trip(self) -> None:
        import json

        ts = datetime(2024, 1, 1, 12, 0, 0)
        signal = Signal("AAPL", "buy", timestamp=ts)
        decoded = json.loads(json.dumps(signal.to_dict()))
        restored = Signal.from_dict(decoded)
        assert restored.timestamp == ts

    def test_from_dict_defaults_missing_keys(self) -> None:
        restored = Signal.from_dict({})
        assert restored.symbol == ""
        assert restored.action == "hold"
        assert restored.strength == 1.0
        assert restored.price is None
        assert restored.metadata == {}

    def test_from_dict_ignores_extra_keys(self) -> None:
        data = Signal("AAPL", "buy").to_dict()
        data["extra"] = 123
        restored = Signal.from_dict(data)
        assert restored.symbol == "AAPL"
        assert restored.action == "buy"
        assert restored.strength == 1.0
        assert restored.price is None
        assert restored.metadata == {}

    @pytest.mark.parametrize(
        "field,value,expected",
        [
            ("strength", float("nan"), 1.0),
            ("strength", float("inf"), 1.0),
            ("strength", "not a number", 1.0),
            ("strength", None, 1.0),
            ("price", float("nan"), 0.0),
            ("price", float("inf"), 0.0),
            ("price", "not a number", 0.0),
        ],
    )
    def test_from_dict_sanitizes_non_finite_numeric_fields(self, field, value, expected):
        """Non-finite and non-numeric signal fields fall back to their defaults."""
        data = {"symbol": "AAPL", "action": "buy", "strength": 0.5, "price": 150.0}
        data[field] = value
        restored = Signal.from_dict(data)
        assert getattr(restored, field) == expected

    def test_from_dict_keeps_missing_price_none(self) -> None:
        """A missing price must stay None instead of being coerced to 0.0."""
        restored = Signal.from_dict({"symbol": "AAPL", "action": "buy"})
        assert restored.price is None
        assert restored.timestamp is not None

    def test_from_dict_missing_timestamp_uses_fixed_epoch(self) -> None:
        """Signal.from_dict uses fixed epoch when timestamp is missing."""
        restored = Signal.from_dict({"symbol": "AAPL", "action": "buy"})
        assert restored.timestamp == datetime(1970, 1, 1)

    def test_from_dict_is_deterministic_without_timestamp(self) -> None:
        """Two Signal.from_dict calls with equal input produce equal timestamps."""
        s1 = Signal.from_dict({"symbol": "AAPL", "action": "buy"})
        s2 = Signal.from_dict({"symbol": "AAPL", "action": "buy"})
        assert s1.timestamp == s2.timestamp == datetime(1970, 1, 1)

    def test_constructor_missing_timestamp_uses_fixed_epoch(self) -> None:
        """Signal constructor assigns fixed epoch when timestamp is None."""
        signal = Signal(symbol="AAPL", action="buy")
        assert signal.timestamp == datetime(1970, 1, 1)


class StrategyWithValidation(Strategy):
    """Concrete strategy with parameter validation for testing."""

    def __init__(self, name: str = "Validated", threshold: float = 10.0) -> None:
        super().__init__(name, {"threshold": threshold})
        self.threshold = threshold

    def validate_parameters(self) -> None:
        if self.threshold <= 0:
            raise ValueError("threshold must be positive")

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        return []


class StrictlyInvalidStrategy(Strategy):
    """Strategy whose validation always fails."""

    def __init__(self, name: str = "StrictlyInvalid") -> None:
        super().__init__(name, {"threshold": 10.0})
        self.threshold = 10.0

    def validate_parameters(self) -> None:
        raise ValueError("always invalid")

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        return []


class NoneAttributeStrategy(Strategy):
    """Strategy with a parameter key whose instance attribute is None."""

    def __init__(self, name: str = "NoneAttribute") -> None:
        super().__init__(name, {"flag": "original"})
        self.flag = None

    def validate_parameters(self) -> None:
        raise ValueError("always invalid")

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        return []


class TestStrategySetParameter:
    """Tests for Strategy.set_parameter with validation and rollback."""

    def test_set_parameter_success(self) -> None:
        """Test successful parameter update without validation error."""
        strategy = StrategyWithValidation(name="Test", threshold=10.0)
        strategy.set_parameter("threshold", 20.0)
        assert strategy.threshold == 20.0
        assert strategy.parameters["threshold"] == 20.0

    def test_set_parameter_rollback_on_validation_failure(self) -> None:
        """Test parameter rollback when validation raises ValueError."""
        strategy = StrategyWithValidation(name="Test", threshold=10.0)
        with pytest.raises(ValueError, match="threshold must be positive"):
            strategy.set_parameter("threshold", -5.0)
        # Verify rollback
        assert strategy.threshold == 10.0
        assert strategy.parameters["threshold"] == 10.0

    def test_set_parameter_rollback_removes_new_key(self) -> None:
        """Test rollback removes a newly added parameter key when validation fails."""
        strategy = StrategyWithValidation(name="Test", threshold=10.0)
        # Add a new parameter that will fail validation (threshold <= 0)
        with pytest.raises(ValueError):
            strategy.set_parameter("threshold", -5.0)
        # The parameter should be rolled back to original value
        assert strategy.parameters["threshold"] == 10.0
        assert strategy.threshold == 10.0

    def test_set_parameter_rollback_restores_attribute(self) -> None:
        """Test rollback restores the instance attribute value."""
        strategy = StrategyWithValidation(name="Test", threshold=10.0)
        with pytest.raises(ValueError):
            strategy.set_parameter("threshold", -5.0)
        # Attribute should be restored to original value
        assert strategy.threshold == 10.0

    def test_set_parameter_rollback_pops_new_parameter_key(self) -> None:
        """Test rollback removes a parameter key that did not exist before.

        The key was absent from parameters (old value None), so the
        tentative insertion is rolled back by removing the key.
        """
        strategy = StrictlyInvalidStrategy(name="Test")
        with pytest.raises(ValueError, match="always invalid"):
            strategy.set_parameter("new_key", "value")
        assert "new_key" not in strategy.parameters
        assert strategy.parameters == {"threshold": 10.0}
        assert strategy.threshold == 10.0

    def test_set_parameter_rollback_deletes_none_attribute(self) -> None:
        """Test rollback deletes an attribute whose old value was None.

        The attribute exists but holds None, so there is no old value
        to restore; the tentative update is rolled back by deleting
        the attribute. The parameter entry itself is restored.
        """
        strategy = NoneAttributeStrategy(name="Test")
        with pytest.raises(ValueError, match="always invalid"):
            strategy.set_parameter("flag", "new")
        assert strategy.parameters["flag"] == "original"
        assert not hasattr(strategy, "flag")

    def test_set_parameter_rollback_restores_none_value_in_real_strategy(self) -> None:
        """Test rollback restores a parameter key whose value was None.

        A parameter entry that legitimately holds None must be restored
        to None, not removed. Distinguishing "key absent" from "key
        present with value None" is the whole point of the rollback:
        some strategies store None in their parameters dict (e.g. an
        optional exit period that defaults to the entry period).
        """
        from quant_trading.strategies.examples import DonchianChannelStrategy

        strategy = DonchianChannelStrategy(name="Test")
        assert strategy.parameters["exit_period"] is None
        with pytest.raises(ValueError, match="invalid exit_period: the value must be positive"):
            strategy.set_parameter("exit_period", -5)
        assert strategy.parameters["exit_period"] is None
        assert strategy.exit_period == 20

    def test_set_parameter_rejects_reserved_attributes_without_mutation(self) -> None:
        """set_parameter rejects reserved base attributes and leaves state intact."""
        from quant_trading.strategies.examples import MovingAverageCrossover

        strategy = MovingAverageCrossover(name="Original", fast_period=5, slow_period=20)
        original_name = strategy.name
        original_parameters = dict(strategy.parameters)
        original_positions = dict(strategy.positions)
        original_generate = strategy.generate_signals

        for key in (
            "name",
            "parameters",
            "signals",
            "positions",
            "generate_signals",
            "set_parameter",
            "get_parameters",
            "update_positions",
            "from_config",
            "description",
            "category",
        ):
            with pytest.raises(ValueError, match="reserved strategy attribute"):
                strategy.set_parameter(key, {})

        assert strategy.name == original_name
        assert strategy.parameters == original_parameters
        assert strategy.positions == original_positions
        assert strategy.generate_signals == original_generate

    def test_set_parameter_allows_new_non_attribute_keys(self) -> None:
        """set_parameter still permits new non-attribute keys (design contract)."""
        from quant_trading.strategies.examples import MovingAverageCrossover

        strategy = MovingAverageCrossover(name="Original", fast_period=5, slow_period=20)
        strategy.set_parameter("custom_note", "keep")
        assert strategy.parameters["custom_note"] == "keep"
        assert strategy.get_parameters()["custom_note"] == "keep"


class TestStrategyManager:
    """Tests for StrategyManager class."""

    def test_init_empty(self) -> None:
        """Test StrategyManager initializes with empty strategies dict."""
        manager = StrategyManager()
        assert manager.strategies == {}

    def test_add_strategy(self) -> None:
        """Test adding a strategy to the manager."""
        manager = StrategyManager()
        strategy = StrategyWithValidation(name="Test1", threshold=5.0)
        manager.add_strategy(strategy)
        assert manager.strategies["Test1"] is strategy

    def test_add_strategy_overwrites(self) -> None:
        """Test adding a strategy with same name overwrites."""
        manager = StrategyManager()
        strategy1 = StrategyWithValidation(name="Test", threshold=5.0)
        strategy2 = StrategyWithValidation(name="Test", threshold=10.0)
        manager.add_strategy(strategy1)
        manager.add_strategy(strategy2)
        assert manager.strategies["Test"] is strategy2

    def test_remove_strategy(self) -> None:
        """Test removing a strategy by name."""
        manager = StrategyManager()
        strategy = StrategyWithValidation(name="Test", threshold=5.0)
        manager.add_strategy(strategy)
        manager.remove_strategy("Test")
        assert "Test" not in manager.strategies

    def test_remove_strategy_unknown_is_noop(self) -> None:
        """Test removing unknown strategy does not raise."""
        manager = StrategyManager()
        manager.remove_strategy("NonExistent")  # Should not raise
        assert manager.strategies == {}

    def test_get_strategy_existing(self) -> None:
        """Test getting an existing strategy by name."""
        manager = StrategyManager()
        strategy = StrategyWithValidation(name="Test", threshold=5.0)
        manager.add_strategy(strategy)
        retrieved = manager.get_strategy("Test")
        assert retrieved is strategy

    def test_get_strategy_unknown_returns_none(self) -> None:
        """Test getting unknown strategy returns None."""
        manager = StrategyManager()
        assert manager.get_strategy("NonExistent") is None

    def test_generate_all_signals(self) -> None:
        """Test generate_all_signals delegates to each strategy."""
        manager = StrategyManager()
        strategy1 = StrategyWithValidation(name="Strat1", threshold=5.0)
        strategy2 = StrategyWithValidation(name="Strat2", threshold=10.0)
        manager.add_strategy(strategy1)
        manager.add_strategy(strategy2)

        data = {"AAPL": pd.DataFrame({"close": [100, 101, 102]})}
        signals = manager.generate_all_signals(data)

        assert "Strat1" in signals
        assert "Strat2" in signals
        assert isinstance(signals["Strat1"], list)
        assert isinstance(signals["Strat2"], list)

    def test_generate_all_signals_empty_manager(self) -> None:
        """Test generate_all_signals with empty manager returns empty dict."""
        manager = StrategyManager()
        data = {"AAPL": pd.DataFrame({"close": [100, 101, 102]})}
        signals = manager.generate_all_signals(data)
        assert signals == {}

    def test_generate_all_signals_with_multiple_strategies(self) -> None:
        """Test generate_all_signals with multiple strategies returns all signals."""
        manager = StrategyManager()
        for i in range(3):
            strategy = StrategyWithValidation(name=f"Strat{i}", threshold=float(i))
            manager.add_strategy(strategy)

        data = {"AAPL": pd.DataFrame({"close": [100, 101, 102]})}
        signals = manager.generate_all_signals(data)

        assert len(signals) == 3
        for i in range(3):
            assert f"Strat{i}" in signals


class TestStrategyValidateParameters:
    """Tests for Strategy.validate_parameters."""

    def test_default_validate_parameters_does_nothing(self) -> None:
        """Test default validate_parameters does not raise."""

        class NoValidationStrategy(Strategy):
            def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
                return []

        strategy = NoValidationStrategy(name="Test")
        # Should not raise
        strategy.validate_parameters()

    def test_validate_parameters_called_in_set_parameter(self) -> None:
        """Test validate_parameters is called during set_parameter."""

        class TrackingStrategy(Strategy):
            def __init__(self, name: str = "Tracking") -> None:
                super().__init__(name)
                self.validate_called = False

            def validate_parameters(self) -> None:
                self.validate_called = True

            def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
                return []

        strategy = TrackingStrategy(name="Test")
        strategy.set_parameter("any_key", "any_value")
        assert strategy.validate_called is True


class TestStrategyDescriptionDerivation:
    """Tests for Strategy.__init_subclass__ description derivation.

    A subclass that does not declare an explicit ``description`` derives it
    from the first line of its docstring, so a misplaced (dead) docstring
    silently leaves ``description`` at ``None``.
    """

    def test_description_is_derived_from_docstring_first_line(self) -> None:
        """A subclass without an explicit description derives it from its docstring."""

        class DocstringStrategy(Strategy):
            """Mean reversion strategy based on RSI levels.

            It buys when RSI is oversold and sells when overbought.
            """

            def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
                return []

        strategy = DocstringStrategy(name="Test")
        assert strategy.description == "Mean reversion strategy based on RSI levels"

    def test_explicit_description_is_preserved(self) -> None:
        """An explicit description attribute is not overridden by the docstring."""

        class ExplicitDescriptionStrategy(Strategy):
            """Some docstring."""

            description = "Explicitly set description"

            def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
                return []

        strategy = ExplicitDescriptionStrategy(name="Test")
        assert strategy.description == "Explicitly set description"

    def test_description_is_none_without_docstring(self) -> None:
        """A subclass with no docstring and no description keeps description None."""

        class NoDocstringStrategy(Strategy):
            def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
                return []

        strategy = NoDocstringStrategy(name="Test")
        assert strategy.description is None


class TestStrategyUpdatePositions:
    """Tests for Strategy.update_positions."""

    def test_update_positions_replaces_tracking(self) -> None:
        """update_positions stores the supplied positions dict."""
        strategy = StrategyWithValidation(name="Test", threshold=10.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=160.0),
        }
        strategy.update_positions(positions)
        assert strategy.positions is positions
        assert strategy.positions["AAPL"].quantity == 100


class TestStrategyGetParameters:
    """Tests for Strategy.get_parameters."""

    def test_get_parameters_returns_a_copy(self) -> None:
        """get_parameters returns a shallow copy of the parameters dict."""
        strategy = StrategyWithValidation(name="Test", threshold=10.0)
        params = strategy.get_parameters()
        assert params == {"threshold": 10.0}
        assert params is not strategy.parameters
        params["threshold"] = 999.0
        assert strategy.parameters["threshold"] == 10.0


class TestStrategyFromConfig:
    """Tests for Strategy.from_config."""

    def test_from_config_creates_strategy(self) -> None:
        """from_config builds a registered strategy from name, type, parameters."""
        strategy = Strategy.from_config(
            {
                "type": "ma",
                "name": "MyMA",
                "parameters": {"fast_period": 5, "slow_period": 20},
            }
        )
        from quant_trading.strategies.examples import MovingAverageCrossover

        assert isinstance(strategy, MovingAverageCrossover)
        assert strategy.name == "MyMA"
        assert strategy.fast_period == 5
        assert strategy.slow_period == 20

    def test_from_config_without_type_raises(self) -> None:
        """from_config raises ValueError when the config lacks a 'type' key."""
        with pytest.raises(ValueError, match="must contain 'type' key"):
            Strategy.from_config({"name": "NoType", "parameters": {}})

    def test_from_config_non_mapping_raises_type_error(self) -> None:
        """from_config rejects non-mapping configs with a clear TypeError."""
        for bad in (None, "ma", [1, 2], 42, (1, 2)):
            with pytest.raises(TypeError, match="'config' must be a mapping"):
                Strategy.from_config(cast(Any, bad))

    def test_from_config_accepts_flat_parameters(self) -> None:
        """from_config accepts direct-construction-style flat parameter keys."""
        from quant_trading.strategies.examples import MovingAverageCrossover

        strategy = Strategy.from_config({"type": "ma", "fast_period": 5, "slow_period": 20})
        ma_strategy = cast(MovingAverageCrossover, strategy)
        assert ma_strategy.fast_period == 5
        assert ma_strategy.slow_period == 20
        assert strategy.get_parameters() == {"fast_period": 5, "slow_period": 20}

    def test_from_config_flat_parameters_do_not_override_nested(self) -> None:
        """Nested 'parameters' take precedence over flat keys with the same name."""
        from quant_trading.strategies.examples import MovingAverageCrossover

        strategy = Strategy.from_config(
            {
                "type": "ma",
                "fast_period": 5,
                "slow_period": 20,
                "parameters": {"fast_period": 3, "slow_period": 7},
            }
        )
        ma_strategy = cast(MovingAverageCrossover, strategy)
        assert ma_strategy.fast_period == 3
        assert ma_strategy.slow_period == 7

    def test_from_config_nested_name_is_strategy_name(self) -> None:
        """A nested 'name' is the strategy name and overrides a top-level name."""
        from quant_trading.strategies.examples import MovingAverageCrossover

        config: dict[str, Any] = {
            "type": "ma",
            "name": "TopLevel",
            "parameters": {"name": "NestedName", "fast_period": 5, "slow_period": 20},
        }
        strategy = Strategy.from_config(config)
        assert isinstance(strategy, MovingAverageCrossover)
        assert strategy.name == "NestedName"
        assert strategy.fast_period == 5
        assert strategy.slow_period == 20
        # the caller's config mapping is not mutated
        assert config["parameters"]["name"] == "NestedName"

    def test_from_config_nested_name_without_top_level_name(self) -> None:
        """A nested 'name' works when the config has no top-level 'name'."""
        strategy = Strategy.from_config(
            {
                "type": "ma",
                "parameters": {"name": "NestedOnly", "fast_period": 5, "slow_period": 20},
            }
        )
        assert strategy.name == "NestedOnly"
        assert strategy.get_parameters() == {"fast_period": 5, "slow_period": 20}

    def test_from_config_rejects_unknown_flat_key(self) -> None:
        """from_config rejects a flat key the strategy does not accept."""
        with pytest.raises(ValueError, match="unsupported strategy config key"):
            Strategy.from_config({"type": "ma", "definitely_not_a_parameter": 5})

    def test_from_config_flat_key_for_unknown_strategy_raises(self) -> None:
        """Flat keys do not hide an unknown strategy type."""
        with pytest.raises(ValueError, match="Unknown strategy"):
            Strategy.from_config({"type": "definitely_not_registered", "fast_period": 5})

    def test_from_config_flat_key_for_permissive_constructor(self) -> None:
        """A permissive **kwargs constructor accepts flat keys it cannot name."""
        from quant_trading.strategies.factory import get_registry

        class PermissiveStrategy(Strategy):
            def __init__(self, name: str = "permissive", **kwargs: Any) -> None:
                super().__init__(name=name, parameters=kwargs)

            def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
                return []

        registry = get_registry()
        registry.register("test_permissive_flat", PermissiveStrategy)
        try:
            strategy = Strategy.from_config({"type": "test_permissive_flat", "custom_note": "keep"})
            assert strategy.get_parameters() == {"custom_note": "keep"}
        finally:
            registry.unregister("test_permissive_flat")

    def test_from_config_rejects_unknown_top_level_key(self) -> None:
        """from_config rejects unknown top-level keys instead of ignoring them."""
        with pytest.raises(ValueError, match="unsupported strategy config key"):
            Strategy.from_config({"type": "ma", "bogus": 1})

    def test_from_config_rejects_non_mapping_parameters(self) -> None:
        """from_config raises TypeError when 'parameters' is not a mapping."""
        with pytest.raises(TypeError, match="'parameters' must be a mapping"):
            Strategy.from_config({"type": "ma", "parameters": []})

    def test_from_config_treats_null_parameters_as_empty(self) -> None:
        """from_config treats an explicit null 'parameters' as an empty mapping."""
        strategy = Strategy.from_config({"type": "ma", "parameters": None})
        assert strategy.get_parameters() == {"fast_period": 10, "slow_period": 30}

    def test_flat_parameters_match_nested_for_every_registered_strategy(self) -> None:
        """Flat and nested parameter configs are equivalent for every strategy."""
        import inspect

        from quant_trading.strategies.base import _flat_parameter_names
        from quant_trading.strategies.factory import get_registry

        for key, strategy_cls in get_registry().get_all().items():
            allowed = _flat_parameter_names(strategy_cls)
            if allowed is None:
                continue
            signature = inspect.signature(strategy_cls.__init__)
            flat = {
                param.name: param.default
                for param in signature.parameters.values()
                if param.name in allowed and param.default is not inspect.Parameter.empty
            }
            if not flat:
                continue
            flat_strategy = Strategy.from_config({"type": key, "name": "FlatProbe", **flat})
            nested_strategy = Strategy.from_config(
                {"type": key, "name": "FlatProbe", "parameters": flat}
            )
            assert flat_strategy.name == nested_strategy.name == "FlatProbe"
            assert flat_strategy.get_parameters() == nested_strategy.get_parameters(), key


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-v"])
