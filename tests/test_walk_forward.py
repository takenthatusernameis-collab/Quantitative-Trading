"""Tests for WalkForwardOptimizer validation and WalkForwardResult.from_dict."""

from datetime import datetime
from typing import Any, cast

import pytest

from quant_trading.data.providers import DataManager
from quant_trading.data.synthetic import create_synthetic_provider
from quant_trading.optimization.base import (
    ParameterGrid,
    ParameterSpace,
    maximize_sharpe,
)
from quant_trading.optimization.walk_forward import WalkForwardOptimizer, WalkForwardResult
from quant_trading.strategies.examples import MovingAverageCrossover


def _minimal_kwargs() -> dict[str, Any]:
    """Return a minimal valid set of WalkForwardOptimizer constructor kwargs."""
    grid = ParameterGrid().add(ParameterSpace("fast_period", values=[5], param_type=int))
    return {
        "strategy_cls": None,
        "param_grid": grid,
        "objective": maximize_sharpe,
        "start": None,
        "end": None,
    }


class TestWalkForwardInitValidation:
    """Tests for input validation in WalkForwardOptimizer.__init__."""

    @pytest.mark.parametrize(
        "initial_capital", [0.0, -1000.0, -1.0, float("nan"), float("inf"), float("-inf")]
    )
    def test_rejects_invalid_initial_capital(self, initial_capital: float) -> None:
        with pytest.raises(ValueError, match="invalid initial_capital"):
            WalkForwardOptimizer(**_minimal_kwargs(), initial_capital=initial_capital)

    @pytest.mark.parametrize("n_windows", [0, -1, -5])
    def test_rejects_invalid_n_windows(self, n_windows: int) -> None:
        with pytest.raises(ValueError, match="invalid n_windows"):
            WalkForwardOptimizer(**_minimal_kwargs(), n_windows=n_windows)

    @pytest.mark.parametrize("n_windows", [2.5, 1.5, 0.5, 3.0001])
    def test_rejects_fractional_n_windows(self, n_windows: float) -> None:
        # n_windows is consumed at run time by range(self.n_windows) during
        # window generation, which requires an integer; a fractional float
        # would crash with an opaque TypeError.
        with pytest.raises(ValueError, match="invalid n_windows"):
            WalkForwardOptimizer(**_minimal_kwargs(), n_windows=cast(int, n_windows))

    @pytest.mark.parametrize("n_windows", [2.0, 1.0, 4.0])
    def test_coerces_integer_valued_float_n_windows(self, n_windows: float) -> None:
        # An integer-valued float (e.g. 5.0) is accepted and stored as an int
        # so it can be used as the window count in range().
        optimizer = WalkForwardOptimizer(**_minimal_kwargs(), n_windows=cast(int, n_windows))
        assert optimizer.n_windows == int(n_windows)
        assert isinstance(optimizer.n_windows, int)

    @pytest.mark.parametrize("train_size", [0.0, -0.1, 1.5])
    def test_rejects_invalid_train_size(self, train_size: float) -> None:
        with pytest.raises(ValueError, match="invalid train_size"):
            WalkForwardOptimizer(**_minimal_kwargs(), train_size=train_size)

    @pytest.mark.parametrize("train_size", [1.0])
    def test_accepts_train_size_upper_boundary(self, train_size: float) -> None:
        optimizer = WalkForwardOptimizer(**_minimal_kwargs(), train_size=train_size)
        assert optimizer.train_size == train_size

    @pytest.mark.parametrize("step_size", [0.0, -0.1, 1.5])
    def test_rejects_invalid_step_size(self, step_size: float) -> None:
        with pytest.raises(ValueError, match="invalid step_size"):
            WalkForwardOptimizer(**_minimal_kwargs(), step_size=step_size)

    @pytest.mark.parametrize("step_size", [1.0])
    def test_accepts_step_size_upper_boundary(self, step_size: float) -> None:
        optimizer = WalkForwardOptimizer(**_minimal_kwargs(), step_size=step_size)
        assert optimizer.step_size == step_size

    @pytest.mark.parametrize(
        "periods_per_year", [0, -1, -252, float("nan"), float("inf"), float("-inf")]
    )
    def test_rejects_invalid_periods_per_year(self, periods_per_year: float) -> None:
        with pytest.raises(ValueError, match="invalid periods_per_year"):
            WalkForwardOptimizer(**_minimal_kwargs(), periods_per_year=cast(int, periods_per_year))

    @pytest.mark.parametrize("periods_per_year", [1])
    def test_accepts_minimal_periods_per_year(self, periods_per_year: int) -> None:
        optimizer = WalkForwardOptimizer(**_minimal_kwargs(), periods_per_year=periods_per_year)
        assert optimizer.periods_per_year == periods_per_year

    @pytest.mark.parametrize("periods_per_year", [252.5, 2.5, 1.5, 252.0001])
    def test_rejects_fractional_periods_per_year(self, periods_per_year: float) -> None:
        # periods_per_year is typed int and forwarded to run_backtest, where
        # _validate_periods_per_year rejects fractional floats. But the optimizer
        # swallows ValueError and scores -inf, so a fractional value would make
        # EVERY combination fail silently with no clear message ("no valid result
        # found"). The fix surfaces the mistake at construction (fail fast).
        with pytest.raises(
            ValueError, match="invalid periods_per_year: the value must be an integer"
        ):
            WalkForwardOptimizer(**_minimal_kwargs(), periods_per_year=cast(int, periods_per_year))

    @pytest.mark.parametrize("periods_per_year", [252.0, 1.0, 4.0])
    def test_coerces_integer_valued_float_periods_per_year(self, periods_per_year: float) -> None:
        # An integer-valued float (e.g. 252.0) is accepted and stored as an int
        # so it works as expected in annualization calculations.
        optimizer = WalkForwardOptimizer(
            **_minimal_kwargs(), periods_per_year=cast(int, periods_per_year)
        )
        assert optimizer.periods_per_year == int(periods_per_year)
        assert isinstance(optimizer.periods_per_year, int)

    @pytest.mark.parametrize("commission", [-0.1, 1.5])
    def test_rejects_invalid_commission(self, commission: float) -> None:
        with pytest.raises(ValueError, match="invalid commission"):
            WalkForwardOptimizer(**_minimal_kwargs(), commission=commission)

    @pytest.mark.parametrize("commission", [0.0, 1.0])
    def test_accepts_commission_boundaries(self, commission: float) -> None:
        optimizer = WalkForwardOptimizer(**_minimal_kwargs(), commission=commission)
        assert optimizer.commission == commission

    @pytest.mark.parametrize("slippage", [-0.1, 1.5])
    def test_rejects_invalid_slippage(self, slippage: float) -> None:
        with pytest.raises(ValueError, match="invalid slippage"):
            WalkForwardOptimizer(**_minimal_kwargs(), slippage=slippage)

    @pytest.mark.parametrize("risk_free_rate", [float("nan"), float("inf"), float("-inf")])
    def test_rejects_invalid_risk_free_rate(self, risk_free_rate: float) -> None:
        with pytest.raises(ValueError, match="invalid risk_free_rate"):
            WalkForwardOptimizer(**_minimal_kwargs(), risk_free_rate=risk_free_rate)

    @pytest.mark.parametrize("n_windows", [True, False, "5", None])
    def test_rejects_bool_and_non_numeric_n_windows(self, n_windows: Any) -> None:
        with pytest.raises(ValueError, match="invalid n_windows"):
            WalkForwardOptimizer(**_minimal_kwargs(), n_windows=n_windows)

    @pytest.mark.parametrize("train_size", [True, False, "0.5", None])
    def test_rejects_bool_and_non_numeric_train_size(self, train_size: Any) -> None:
        with pytest.raises(ValueError, match="invalid train_size"):
            WalkForwardOptimizer(**_minimal_kwargs(), train_size=train_size)

    @pytest.mark.parametrize("risk_free_rate", [True, False, "0.02", None])
    def test_rejects_bool_and_non_numeric_risk_free_rate(self, risk_free_rate: Any) -> None:
        with pytest.raises(ValueError, match="invalid risk_free_rate"):
            WalkForwardOptimizer(**_minimal_kwargs(), risk_free_rate=risk_free_rate)

    @pytest.mark.parametrize("risk_free_rate", [0.0, 0.02, 0.10, -0.01])
    def test_accepts_finite_risk_free_rate(self, risk_free_rate: float) -> None:
        optimizer = WalkForwardOptimizer(**_minimal_kwargs(), risk_free_rate=risk_free_rate)
        assert optimizer.risk_free_rate == risk_free_rate

    @pytest.mark.parametrize("slippage", [0.0, 1.0])
    def test_accepts_slippage_boundaries(self, slippage: float) -> None:
        optimizer = WalkForwardOptimizer(**_minimal_kwargs(), slippage=slippage)
        assert optimizer.slippage == slippage

    def test_accepts_all_boundary_valid_values(self) -> None:
        optimizer = WalkForwardOptimizer(
            **_minimal_kwargs(),
            initial_capital=1.0,
            n_windows=1,
            train_size=1.0,
            step_size=1.0,
            periods_per_year=1,
            commission=0.0,
            slippage=0.0,
        )
        assert optimizer.initial_capital == 1.0
        assert optimizer.n_windows == 1
        assert optimizer.train_size == 1.0
        assert optimizer.step_size == 1.0
        assert optimizer.periods_per_year == 1
        assert optimizer.commission == 0.0
        assert optimizer.slippage == 0.0


class TestWalkForwardResultFromDictAnchored:
    """Regression tests for ``WalkForwardResult.from_dict`` ``anchored`` handling."""

    @pytest.mark.parametrize("value", ["no", "false", 0, 1, None, 0.5, [], {}])
    def test_non_bool_anchored_raises(self, value: Any) -> None:
        with pytest.raises(TypeError, match="anchored must be a bool"):
            WalkForwardResult.from_dict({"anchored": value})

    def test_missing_anchored_defaults_true(self) -> None:
        assert WalkForwardResult.from_dict({}).anchored is True

    def test_bool_anchored_accepted(self) -> None:
        assert WalkForwardResult.from_dict({"anchored": False}).anchored is False
        assert WalkForwardResult.from_dict({"anchored": True}).anchored is True

    def test_lenient_windows_and_combined_handling_preserved(self) -> None:
        result = WalkForwardResult.from_dict(
            {"windows": ["garbage", 42], "combined_test_result": "x", "anchored": False}
        )
        assert result.windows == []
        assert result.combined_test_result is None
        assert result.anchored is False


class TestWalkForwardReversedBounds:
    """Reversed start/end bounds are normalized to chronological order."""

    def test_generate_windows_matches_normal_bounds(self) -> None:
        normal = WalkForwardOptimizer(
            strategy_cls=cast(Any, None),
            param_grid=ParameterGrid(),
            objective=maximize_sharpe,
            start=datetime(2024, 1, 1),
            end=datetime(2024, 1, 11),
            n_windows=2,
            train_size=0.5,
            anchored=True,
        )
        reversed_bounds = WalkForwardOptimizer(
            strategy_cls=cast(Any, None),
            param_grid=ParameterGrid(),
            objective=maximize_sharpe,
            start=datetime(2024, 1, 11),
            end=datetime(2024, 1, 1),
            n_windows=2,
            train_size=0.5,
            anchored=True,
        )

        def windows(
            optimizer: WalkForwardOptimizer,
        ) -> list[tuple[datetime, datetime, datetime, datetime]]:
            return [
                (w.train_start, w.train_end, w.test_start, w.test_end)
                for w in optimizer._generate_windows()
            ]

        assert windows(reversed_bounds) == windows(normal)

    def test_run_with_reversed_bounds_produces_windows(self) -> None:
        provider = create_synthetic_provider(
            ["AAPL"], days=120, seed=42, end_date=datetime(2024, 4, 30)
        )
        data_manager = DataManager([provider])
        grid = (
            ParameterGrid()
            .add(ParameterSpace("fast_period", values=[5], param_type=int))
            .add(ParameterSpace("slow_period", values=[20], param_type=int))
        )
        optimizer = WalkForwardOptimizer(
            strategy_cls=MovingAverageCrossover,
            param_grid=grid,
            objective=maximize_sharpe,
            symbols=["AAPL"],
            start=datetime(2024, 4, 30),
            end=datetime(2024, 1, 1),
            n_windows=2,
            train_size=0.5,
            data_manager=data_manager,
        )

        result = optimizer.run()

        assert len(result.windows) == 2
        assert result.combined_test_result is not None
