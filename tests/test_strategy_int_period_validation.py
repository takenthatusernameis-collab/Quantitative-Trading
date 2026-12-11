"""Invariant tests for integer period validation across all built-in strategies.

Period parameters are typed ``int`` and used as rolling-window sizes, so they
follow the framework-wide integer convention: fractional values are rejected
at construction with ``ValueError`` and integer-valued floats (e.g. ``14.0``)
are coerced to ``int``. Before this invariant was enforced, a float period
passed the range predicate and then crashed in ``generate_signals`` because
pandas requires an integer rolling window.
"""

import inspect
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.base import Strategy
from quant_trading.strategies.examples import (
    BollingerBandsStrategy,
    DonchianChannelStrategy,
    MovingAverageCrossover,
    RSIStrategy,
    _validate_init_param,
    _validate_int_init_param,
)
from quant_trading.strategies.factory import list_strategies


def _period_cases() -> list[tuple[str, type, str, int]]:
    """Collect (registry key, class, parameter name, default) for int periods."""
    cases: list[tuple[str, type, str, int]] = []
    for key, cls in sorted(list_strategies().items()):
        for param in inspect.signature(cls.__init__).parameters.values():
            if param.name == "self" or "period" not in param.name:
                continue
            default = param.default
            if isinstance(default, bool) or not isinstance(default, int):
                continue
            cases.append((key, cls, param.name, default))
    return cases


PERIOD_CASES = _period_cases()


def _case_ids(case: tuple[str, type, str, int]) -> str:
    key, _cls, param_name, _default = case
    return f"{key}.{param_name}"


def _ohlcv_frame(n: int = 40) -> pd.DataFrame:
    closes = [100.0 + i for i in range(n)]
    index = pd.date_range("2024-01-01", periods=n, freq="D")
    frame: pd.DataFrame = pd.DataFrame(
        {
            "open": closes,
            "high": [c + 1.0 for c in closes],
            "low": [c - 1.0 for c in closes],
            "close": closes,
            "volume": [1000.0] * n,
        },
        index=index,
    )
    return frame


class TestIntPeriodValidationAcrossStrategies:
    """Every built-in strategy rejects fractional and coerces float periods."""

    def test_cases_cover_every_registered_strategy(self) -> None:
        keys = {key for key, _cls, _param, _default in PERIOD_CASES}
        # vwap/anchored_vwap are session-anchored and sar is parameterised by
        # float step/max_step, so none of them has an integer period parameter.
        assert keys == set(list_strategies()) - {"vwap", "anchored_vwap", "sar"}

    @pytest.mark.parametrize("case", PERIOD_CASES, ids=_case_ids)
    def test_fractional_period_rejected(self, case: tuple[str, type, str, int]) -> None:
        _key, cls, param_name, default = case
        with pytest.raises(
            ValueError, match=rf"invalid {param_name}: the value must be an integer"
        ):
            cls(**{param_name: default + 0.5})

    @pytest.mark.parametrize("case", PERIOD_CASES, ids=_case_ids)
    def test_integer_valued_float_period_coerced(self, case: tuple[str, type, str, int]) -> None:
        _key, cls, param_name, default = case
        strategy = cls(**{param_name: float(default)})
        value = getattr(strategy, param_name)
        assert value == default
        assert isinstance(value, int)
        assert not isinstance(value, bool)

    def test_optional_exit_period_also_validated_as_int(self) -> None:
        with pytest.raises(ValueError, match="invalid exit_period: the value must be an integer"):
            DonchianChannelStrategy(period=20, exit_period=10.5)  # type: ignore[arg-type]
        strategy = DonchianChannelStrategy(period=20, exit_period=10.0)  # type: ignore[arg-type]
        assert strategy.exit_period == 10
        assert isinstance(strategy.exit_period, int)

    @pytest.mark.parametrize(
        "strategy",
        [
            RSIStrategy(period=14.0),  # type: ignore[arg-type]
            BollingerBandsStrategy(period=20.0),  # type: ignore[arg-type]
            MovingAverageCrossover(fast_period=10.0, slow_period=30.0),  # type: ignore[arg-type]
        ],
    )
    def test_coerced_period_usable_in_generate_signals(self, strategy: object) -> None:
        signals = strategy.generate_signals({"AAPL": _ohlcv_frame()})  # type: ignore[attr-defined]
        assert isinstance(signals, list)

    def test_set_parameter_rejects_fractional_and_rolls_back(self) -> None:
        strategy = RSIStrategy(period=14)
        with pytest.raises(ValueError, match="invalid period: the value must be an integer"):
            strategy.set_parameter("period", 14.5)
        assert strategy.period == 14
        strategy.set_parameter("period", 21.0)
        assert strategy.period == 21
        assert isinstance(strategy.period, int)

    @pytest.mark.parametrize("case", PERIOD_CASES, ids=_case_ids)
    def test_parameters_dict_synced_after_float_construction(
        self, case: tuple[str, type, str, int]
    ) -> None:
        _key, cls, param_name, default = case
        strategy = cls(**{param_name: float(default)})
        # The parameters dict (and get_parameters()) must agree with the
        # coerced int attribute, not keep the raw float.
        assert strategy.parameters[param_name] == default
        assert type(strategy.parameters[param_name]) is int
        assert type(strategy.get_parameters()[param_name]) is int

    @pytest.mark.parametrize("case", PERIOD_CASES, ids=_case_ids)
    def test_parameters_dict_synced_after_set_parameter(
        self, case: tuple[str, type, str, int]
    ) -> None:
        _key, cls, param_name, default = case
        strategy = cls()
        strategy.set_parameter(param_name, float(default))
        assert strategy.parameters[param_name] == default
        assert type(strategy.parameters[param_name]) is int
        assert type(strategy.get_parameters()[param_name]) is int

    def test_donchian_optional_exit_period_none_preserved_in_dict(self) -> None:
        strategy = DonchianChannelStrategy(period=20.0)  # type: ignore[arg-type]
        assert strategy.parameters["period"] == 20
        assert type(strategy.parameters["period"]) is int
        # exit_period=None in the dict is intentional storage meaning
        # "fall back to period"; syncing must not overwrite it with the
        # attribute value (which defaults to the entry period).
        assert strategy.parameters["exit_period"] is None
        assert strategy.get_parameters()["exit_period"] is None
        assert strategy.exit_period == 20
        strategy.set_parameter("period", 25.0)
        assert strategy.parameters["period"] == 25
        assert type(strategy.parameters["period"]) is int
        assert strategy.parameters["exit_period"] is None

    def test_donchian_exit_period_synced_when_given(self) -> None:
        strategy = DonchianChannelStrategy(period=20, exit_period=10.0)  # type: ignore[arg-type]
        assert strategy.parameters["exit_period"] == 10
        assert type(strategy.parameters["exit_period"]) is int
        assert type(strategy.get_parameters()["exit_period"]) is int


class TestParametersDictSyncForCustomStrategies:
    """The base-class wrapping syncs any subclass that coerces in validate."""

    def test_custom_strategy_coercion_synced_to_dict(self) -> None:
        class CoercingStrategy(Strategy):
            def __init__(self, period: float = 14.0) -> None:
                super().__init__("Coercing", {"period": period})
                self.period = period

            def validate_parameters(self) -> None:
                self.period = int(self.period)

            def generate_signals(self, data: dict[str, pd.DataFrame]) -> list:
                return []

        strategy = CoercingStrategy(period=14.0)
        strategy.validate_parameters()
        assert strategy.period == 14
        assert strategy.parameters["period"] == 14
        assert type(strategy.parameters["period"]) is int
        strategy.set_parameter("period", 21.0)
        assert strategy.parameters["period"] == 21
        assert type(strategy.parameters["period"]) is int
        assert type(strategy.get_parameters()["period"]) is int


class TestNumpyScalarParameters:
    """Numpy scalars are valid numeric parameters, like Python scalars.

    Numpy integers are not Python ``int`` subclasses (and ``np.float32`` is
    not a ``float`` subclass), so an ``isinstance(value, (int, float))``
    check rejected them while accepting ``np.float64`` purely by accident
    of its type hierarchy -- even though pandas happily uses ``np.int64``
    as a rolling window.
    """

    @pytest.mark.parametrize(
        "value",
        [
            np.int64(14),
            np.int32(14),
            np.uint64(14),
            np.float16(14.0),
            np.float32(14.0),
            np.float64(14.0),
        ],
    )
    def test_numpy_integer_valued_period_accepted_and_coerced(self, value: object) -> None:
        strategy = RSIStrategy(period=value)  # type: ignore[arg-type]
        assert strategy.period == 14
        assert type(strategy.period) is int
        assert strategy.parameters["period"] == 14
        assert type(strategy.parameters["period"]) is int
        assert type(strategy.get_parameters()["period"]) is int

    def test_numpy_period_via_set_parameter(self) -> None:
        strategy = RSIStrategy(period=14)
        strategy.set_parameter("period", np.int64(21))
        assert strategy.period == 21
        assert type(strategy.period) is int
        assert type(strategy.parameters["period"]) is int

    def test_numpy_fractional_period_rejected(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be an integer"):
            RSIStrategy(period=np.float32(14.5))  # type: ignore[arg-type]

    def test_numpy_integer_float_parameter_accepted(self) -> None:
        strategy = RSIStrategy(oversold=np.int64(25))  # type: ignore[arg-type]
        assert strategy.oversold == 25
        strategy = RSIStrategy(oversold=np.float32(25.0))  # type: ignore[arg-type]
        assert strategy.oversold == 25

    def test_numpy_bool_period_rejected(self) -> None:
        with pytest.raises(ValueError, match=r"invalid period: the value must be positive"):
            RSIStrategy(period=np.bool_(True))  # type: ignore[arg-type]

    def test_fraction_period_accepted_only_when_integral(self) -> None:
        strategy = RSIStrategy(period=Fraction(14, 1))  # type: ignore[arg-type]
        assert strategy.period == 14
        assert type(strategy.period) is int
        assert type(strategy.parameters["period"]) is int
        with pytest.raises(ValueError, match="invalid period: the value must be an integer"):
            RSIStrategy(period=Fraction(29, 2))  # type: ignore[arg-type]

    def test_helpers_accept_numpy_scalars(self) -> None:
        assert (
            _validate_int_init_param(
                np.int64(14), "period", lambda v: v > 0, "the value must be positive"
            )
            == 14
        )
        _validate_init_param(
            np.int32(30), "oversold", lambda v: 0 < v < 100, "the value must be between 0 and 100"
        )
        _validate_init_param(
            np.float32(30.0),
            "oversold",
            lambda v: 0 < v < 100,
            "the value must be between 0 and 100",
        )


class TestValidateIntInitParam:
    """Direct tests for the shared integer validation helper."""

    def test_accepts_int_and_integer_valued_float(self) -> None:
        assert (
            _validate_int_init_param(14, "period", lambda v: v > 0, "the value must be positive")
            == 14
        )
        coerced = _validate_int_init_param(
            14.0, "period", lambda v: v > 0, "the value must be positive"
        )
        assert coerced == 14
        assert isinstance(coerced, int)

    @pytest.mark.parametrize("value", [14.5, -2.5])
    def test_rejects_fractional(self, value: float) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be an integer"):
            _validate_int_init_param(
                value, "period", lambda v: v > -100, "the value must be above -100"
            )

    @pytest.mark.parametrize("value,expected", [(True, r"\(got True\)"), ("14", r"\(got 14\)")])
    def test_rejects_bool_and_non_numeric_with_predicate_message(
        self, value: object, expected: str
    ) -> None:
        with pytest.raises(
            ValueError, match=rf"invalid period: the value must be positive {expected}"
        ):
            _validate_int_init_param(value, "period", lambda v: v > 0, "the value must be positive")

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf"), 0, -3])
    def test_rejects_non_finite_and_out_of_range(self, value: float) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            _validate_int_init_param(value, "period", lambda v: v > 0, "the value must be positive")
