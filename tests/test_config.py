"""Tests for configuration management."""

import json
import os
import tempfile
from datetime import datetime
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast

import numpy as np
import pytest
import yaml

from quant_trading.config.settings import (
    BacktestConfig,
    Config,
    DataConfig,
    PortfolioConfig,
    RiskConfig,
)


class TestBacktestConfig:
    """Tests for BacktestConfig."""

    def test_defaults(self) -> None:
        config = BacktestConfig()
        assert config.initial_capital == 100000.0
        assert config.commission == 0.001
        assert config.slippage == 0.0005
        assert config.risk_free_rate == 0.02
        assert config.periods_per_year == 252

    def test_custom(self) -> None:
        config = BacktestConfig(initial_capital=50000.0, commission=0.002)
        assert config.initial_capital == 50000.0
        assert config.commission == 0.002

    def test_periods_per_year_is_configurable(self) -> None:
        """Non-daily annualization periods must be configurable."""
        config = BacktestConfig(periods_per_year=12)
        assert config.periods_per_year == 12

    @pytest.mark.parametrize(
        "initial_capital", [0.0, -1000.0, float("nan"), float("inf"), float("-inf")]
    )
    def test_rejects_invalid_initial_capital(self, initial_capital: float) -> None:
        with pytest.raises(ValueError, match="invalid initial_capital"):
            BacktestConfig(initial_capital=initial_capital)

    @pytest.mark.parametrize(
        "periods_per_year",
        [0, -1, float("nan"), float("inf"), float("-inf")],
    )
    def test_rejects_invalid_periods_per_year(self, periods_per_year: int) -> None:
        with pytest.raises(ValueError, match="invalid periods_per_year"):
            BacktestConfig(periods_per_year=cast(int, periods_per_year))

    @pytest.mark.parametrize("periods_per_year", [252.5, 2.5, 1.5, 252.0001])
    def test_rejects_fractional_periods_per_year(self, periods_per_year: float) -> None:
        with pytest.raises(
            ValueError, match="invalid periods_per_year: the value must be an integer"
        ):
            BacktestConfig(periods_per_year=cast(int, periods_per_year))

    @pytest.mark.parametrize("periods_per_year", [252.0, 1.0, 4.0])
    def test_coerces_integer_valued_float_periods_per_year(self, periods_per_year: float) -> None:
        # An integer-valued float (e.g. 252.0) is accepted and stored as an int.
        config = BacktestConfig(periods_per_year=cast(int, periods_per_year))
        assert config.periods_per_year == int(periods_per_year)
        assert isinstance(config.periods_per_year, int)

    @pytest.mark.parametrize("commission", [-0.1, 1.5])
    def test_rejects_invalid_commission(self, commission: float) -> None:
        with pytest.raises(ValueError, match="invalid commission"):
            BacktestConfig(commission=commission)

    @pytest.mark.parametrize("slippage", [-0.1, 1.5])
    def test_rejects_invalid_slippage(self, slippage: float) -> None:
        with pytest.raises(ValueError, match="invalid slippage"):
            BacktestConfig(slippage=slippage)

    @pytest.mark.parametrize("risk_free_rate", [float("nan"), float("inf"), float("-inf")])
    def test_rejects_non_finite_risk_free_rate(self, risk_free_rate: float) -> None:
        with pytest.raises(ValueError, match="invalid risk_free_rate"):
            BacktestConfig(risk_free_rate=risk_free_rate)

    def test_accepts_negative_finite_risk_free_rate(self) -> None:
        config = BacktestConfig(risk_free_rate=-0.01)
        assert config.risk_free_rate == -0.01

    def test_accepts_boundary_valid_values(self) -> None:
        config = BacktestConfig(
            initial_capital=1.0,
            commission=0.0,
            slippage=1.0,
            periods_per_year=1,
        )
        assert config.initial_capital == 1.0
        assert config.commission == 0.0
        assert config.slippage == 1.0
        assert config.periods_per_year == 1

    def test_from_dict_rejects_invalid_values(self) -> None:
        with pytest.raises(ValueError, match="invalid commission"):
            BacktestConfig.from_dict({"commission": 1.5})

    @pytest.mark.parametrize(
        "field,value",
        [
            ("risk_free_rate", float("nan")),
            ("risk_free_rate", float("inf")),
            ("risk_free_rate", float("-inf")),
            ("risk_free_rate", True),
            ("risk_free_rate", "0.02"),
            ("risk_free_rate", None),
            ("initial_capital", True),
            ("initial_capital", float("nan")),
            ("initial_capital", "abc"),
            ("initial_capital", None),
            ("commission", True),
            ("commission", float("nan")),
            ("commission", "0.5"),
            ("commission", None),
            ("slippage", True),
            ("slippage", float("nan")),
            ("slippage", "-0.01"),
            ("slippage", None),
            ("periods_per_year", True),
            ("periods_per_year", float("nan")),
            ("periods_per_year", "252"),
            ("periods_per_year", None),
        ],
    )
    def test_from_dict_rejects_invalid_backtest_params(self, field: str, value: Any) -> None:
        """from_dict rejects invalid values via ``__post_init__`` instead of
        silently coercing them through ``_finite`` to a default (which let
        booleans, non-numeric and non-finite values slip past validation).

        Direct construction and dictionary construction now behave identically,
        matching the ``__post_init__`` docstring promise.
        """
        with pytest.raises(ValueError, match=f"invalid {field}:"):
            BacktestConfig.from_dict({field: value})

    def test_from_yaml_rejects_invalid_values(self, tmp_path: Path) -> None:
        path = tmp_path / "config.yaml"
        path.write_text("backtest:\n  slippage: -0.05\n")
        with pytest.raises(ValueError, match="invalid slippage"):
            Config.from_yaml(str(path))

    @pytest.mark.parametrize(
        "field,value",
        [
            ("initial_capital", True),
            ("initial_capital", False),
            ("initial_capital", "100000"),
            ("initial_capital", None),
            ("periods_per_year", True),
            ("periods_per_year", False),
            ("periods_per_year", "252"),
            ("periods_per_year", None),
            ("commission", True),
            ("commission", False),
            ("commission", "0.001"),
            ("commission", None),
            ("slippage", True),
            ("slippage", False),
            ("slippage", "0.0005"),
            ("slippage", None),
            ("risk_free_rate", True),
            ("risk_free_rate", False),
            ("risk_free_rate", "0.02"),
            ("risk_free_rate", None),
        ],
    )
    def test_rejects_bool_and_non_numeric_backtest_params(self, field: str, value: Any) -> None:
        """Booleans and non-numeric values raise a clear ValueError instead of
        being silently coerced (True -> 1) or raising an opaque TypeError."""
        with pytest.raises(ValueError, match=f"invalid {field}:"):
            BacktestConfig(**{field: value})


class TestRiskConfig:
    """Tests for RiskConfig."""

    def test_defaults(self) -> None:
        config = RiskConfig()
        assert config.max_position_size == 0.1
        assert config.max_drawdown == 0.20
        assert config.max_leverage == 1.0
        assert config.trailing_stop_pct == 0.0
        assert config.trailing_stop_activation_pct == 0.0

    def test_trailing_stop_is_configurable(self) -> None:
        config = RiskConfig(trailing_stop_pct=0.08, trailing_stop_activation_pct=0.05)
        assert config.trailing_stop_pct == 0.08
        assert config.trailing_stop_activation_pct == 0.05

    @pytest.mark.parametrize("max_position_size", [0.0, -0.1, 1.5])
    def test_rejects_invalid_max_position_size(self, max_position_size: float) -> None:
        with pytest.raises(ValueError, match="invalid max_position_size"):
            RiskConfig(max_position_size=max_position_size)

    @pytest.mark.parametrize("max_portfolio_risk", [0.0, -0.1, 1.5])
    def test_rejects_invalid_max_portfolio_risk(self, max_portfolio_risk: float) -> None:
        with pytest.raises(ValueError, match="invalid max_portfolio_risk"):
            RiskConfig(max_portfolio_risk=max_portfolio_risk)

    @pytest.mark.parametrize("max_drawdown", [-0.1, 1.5])
    def test_rejects_invalid_max_drawdown(self, max_drawdown: float) -> None:
        with pytest.raises(ValueError, match="invalid max_drawdown"):
            RiskConfig(max_drawdown=max_drawdown)

    @pytest.mark.parametrize("stop_loss_pct", [-0.1, 1.5])
    def test_rejects_invalid_stop_loss_pct(self, stop_loss_pct: float) -> None:
        with pytest.raises(ValueError, match="invalid stop_loss_pct"):
            RiskConfig(stop_loss_pct=stop_loss_pct)

    @pytest.mark.parametrize("take_profit_pct", [-0.1, 1.5])
    def test_rejects_invalid_take_profit_pct(self, take_profit_pct: float) -> None:
        with pytest.raises(ValueError, match="invalid take_profit_pct"):
            RiskConfig(take_profit_pct=take_profit_pct)

    @pytest.mark.parametrize("max_leverage", [0.0, -1.0, float("nan"), float("inf"), float("-inf")])
    def test_rejects_invalid_max_leverage(self, max_leverage: float) -> None:
        with pytest.raises(ValueError, match="invalid max_leverage"):
            RiskConfig(max_leverage=max_leverage)

    @pytest.mark.parametrize("max_leverage", [True, False, "1.0", None])
    def test_rejects_bool_and_non_numeric_max_leverage(self, max_leverage: Any) -> None:
        with pytest.raises(ValueError, match="invalid max_leverage"):
            RiskConfig(max_leverage=max_leverage)

    @pytest.mark.parametrize(
        "field,value",
        [
            ("max_position_size", True),
            ("max_portfolio_risk", False),
            ("max_drawdown", True),
            ("stop_loss_pct", False),
            ("take_profit_pct", True),
            ("trailing_stop_pct", False),
            ("trailing_stop_activation_pct", True),
        ],
    )
    def test_rejects_bool_risk_values(self, field: str, value: Any) -> None:
        with pytest.raises(ValueError, match=f"invalid {field}"):
            RiskConfig(**{field: value})

    @pytest.mark.parametrize(
        "field,value",
        [
            ("max_position_size", "0.1"),
            ("max_portfolio_risk", None),
            ("max_drawdown", []),
            ("stop_loss_pct", {}),
            ("take_profit_pct", float("nan")),
            ("trailing_stop_pct", float("inf")),
            ("trailing_stop_activation_pct", "-1"),
        ],
    )
    def test_rejects_non_numeric_and_non_finite_risk_values(self, field: str, value: Any) -> None:
        with pytest.raises(ValueError, match=f"invalid {field}"):
            RiskConfig(**{field: value})

    @pytest.mark.parametrize("trailing_stop_pct", [-0.1, 1.5])
    def test_rejects_invalid_trailing_stop_pct(self, trailing_stop_pct: float) -> None:
        with pytest.raises(ValueError, match="invalid trailing_stop_pct"):
            RiskConfig(trailing_stop_pct=trailing_stop_pct)

    @pytest.mark.parametrize("trailing_stop_activation_pct", [-0.1, 1.5])
    def test_rejects_invalid_trailing_stop_activation_pct(
        self, trailing_stop_activation_pct: float
    ) -> None:
        with pytest.raises(ValueError, match="invalid trailing_stop_activation_pct"):
            RiskConfig(trailing_stop_activation_pct=trailing_stop_activation_pct)

    def test_accepts_boundary_valid_values(self) -> None:
        config = RiskConfig(
            max_position_size=1.0,
            max_portfolio_risk=1.0,
            max_drawdown=0.0,
            stop_loss_pct=0.0,
            take_profit_pct=1.0,
            max_leverage=1.0,
            trailing_stop_pct=0.0,
            trailing_stop_activation_pct=1.0,
        )
        assert config.max_position_size == 1.0
        assert config.max_portfolio_risk == 1.0
        assert config.max_drawdown == 0.0
        assert config.stop_loss_pct == 0.0
        assert config.take_profit_pct == 1.0
        assert config.max_leverage == 1.0
        assert config.trailing_stop_pct == 0.0
        assert config.trailing_stop_activation_pct == 1.0

    def test_from_dict_rejects_invalid_values(self) -> None:
        with pytest.raises(ValueError, match="invalid max_drawdown"):
            RiskConfig.from_dict({"max_drawdown": 1.5})

    def test_from_yaml_rejects_invalid_values(self, tmp_path: Path) -> None:
        path = tmp_path / "config.yaml"
        path.write_text("risk:\n  max_position_size: 0\n")
        with pytest.raises(ValueError, match="invalid max_position_size"):
            Config.from_yaml(str(path))


class TestPortfolioConfig:
    """Tests for PortfolioConfig."""

    def test_defaults(self) -> None:
        config = PortfolioConfig()
        assert config.rebalance_frequency == "monthly"
        assert config.max_positions == 20

    @pytest.mark.parametrize("max_positions", [0, -1, float("nan"), float("inf"), float("-inf")])
    def test_rejects_invalid_max_positions(self, max_positions: int) -> None:
        with pytest.raises(ValueError, match="invalid max_positions"):
            PortfolioConfig(max_positions=max_positions)

    @pytest.mark.parametrize("max_positions", [True, False, "20", None])
    def test_rejects_bool_and_non_numeric_max_positions(self, max_positions: int) -> None:
        with pytest.raises(ValueError, match="invalid max_positions"):
            PortfolioConfig(max_positions=max_positions)

    @pytest.mark.parametrize("min_position_size", [-0.1, 1.5])
    def test_rejects_invalid_min_position_size(self, min_position_size: float) -> None:
        with pytest.raises(ValueError, match="invalid min_position_size"):
            PortfolioConfig(min_position_size=min_position_size)

    def test_accepts_boundary_valid_values(self) -> None:
        config = PortfolioConfig(max_positions=1, min_position_size=0.0)
        assert config.max_positions == 1
        assert config.min_position_size == 0.0
        config = PortfolioConfig(max_positions=5, min_position_size=1.0)
        assert config.max_positions == 5
        assert config.min_position_size == 1.0

    def test_from_dict_rejects_invalid_values(self) -> None:
        with pytest.raises(ValueError, match="invalid max_positions"):
            PortfolioConfig.from_dict({"max_positions": 0})

    def test_from_yaml_rejects_invalid_values(self, tmp_path: Path) -> None:
        path = tmp_path / "config.yaml"
        path.write_text("portfolio:\n  min_position_size: -0.05\n")
        with pytest.raises(ValueError, match="invalid min_position_size"):
            Config.from_yaml(str(path))


class TestDataConfig:
    """Tests for DataConfig."""

    def test_defaults(self) -> None:
        config = DataConfig()
        assert config.provider == "yfinance"
        assert config.default_interval == "1d"

    @pytest.mark.parametrize("provider", ["", None])
    def test_rejects_invalid_provider(self, provider: str) -> None:
        with pytest.raises(ValueError, match="invalid provider"):
            DataConfig(provider=provider)

    @pytest.mark.parametrize("default_interval", ["", None])
    def test_rejects_invalid_default_interval(self, default_interval: str) -> None:
        with pytest.raises(ValueError, match="invalid default_interval"):
            DataConfig(default_interval=default_interval)

    @pytest.mark.parametrize("default_period", ["", None])
    def test_rejects_invalid_default_period(self, default_period: str) -> None:
        with pytest.raises(ValueError, match="invalid default_period"):
            DataConfig(default_period=default_period)

    @pytest.mark.parametrize(
        "synthetic_days", [0, -1, -365, float("nan"), float("inf"), float("-inf")]
    )
    def test_rejects_invalid_synthetic_days(self, synthetic_days: int) -> None:
        with pytest.raises(ValueError, match="invalid synthetic_days"):
            DataConfig(synthetic_days=synthetic_days)

    @pytest.mark.parametrize(
        "synthetic_seed",
        [-1, -365, 2**32, 2**32 + 100, float("nan"), float("inf"), float("-inf")],
    )
    def test_rejects_invalid_synthetic_seed(self, synthetic_seed: int) -> None:
        with pytest.raises(ValueError, match="invalid synthetic_seed"):
            DataConfig(synthetic_seed=synthetic_seed)

    @pytest.mark.parametrize("synthetic_days", [True, False, "365", None])
    def test_rejects_bool_and_non_numeric_synthetic_days(self, synthetic_days: int) -> None:
        with pytest.raises(ValueError, match="invalid synthetic_days"):
            DataConfig(synthetic_days=synthetic_days)

    @pytest.mark.parametrize("synthetic_seed", [True, False, "42", None])
    def test_rejects_bool_and_non_numeric_synthetic_seed(self, synthetic_seed: int) -> None:
        with pytest.raises(ValueError, match="invalid synthetic_seed"):
            DataConfig(synthetic_seed=synthetic_seed)

    @pytest.mark.parametrize("synthetic_seed", [0, 42, 2**32 - 1])
    def test_accepts_valid_synthetic_seed(self, synthetic_seed: int) -> None:
        config = DataConfig(synthetic_seed=synthetic_seed)
        assert config.synthetic_seed == synthetic_seed

    def test_accepts_boundary_valid_values(self) -> None:
        config = DataConfig(
            provider="yfinance",
            default_interval="1d",
            default_period="1y",
            synthetic_days=1,
        )
        assert config.provider == "yfinance"
        assert config.default_interval == "1d"
        assert config.default_period == "1y"
        assert config.synthetic_days == 1

    def test_from_dict_rejects_invalid_values(self) -> None:
        with pytest.raises(ValueError, match="invalid synthetic_days"):
            DataConfig.from_dict({"synthetic_days": 0})
        with pytest.raises(ValueError, match="invalid synthetic_seed"):
            DataConfig.from_dict({"synthetic_seed": -1})
        with pytest.raises(ValueError, match="invalid synthetic_seed"):
            DataConfig.from_dict({"synthetic_seed": 2**32})

    def test_from_yaml_rejects_invalid_values(self, tmp_path: Path) -> None:
        path = tmp_path / "config.yaml"
        path.write_text('data:\n  provider: ""\n')
        with pytest.raises(ValueError, match="invalid provider"):
            Config.from_yaml(str(path))
        path.write_text("data:\n  synthetic_seed: -1\n")
        with pytest.raises(ValueError, match="invalid synthetic_seed"):
            Config.from_yaml(str(path))
        path.write_text("data:\n  synthetic_seed: 4294967296\n")
        with pytest.raises(ValueError, match="invalid synthetic_seed"):
            Config.from_yaml(str(path))


class TestConfig:
    """Tests for the main Config class."""

    def test_default_initialization(self) -> None:
        config = Config()
        assert isinstance(config.backtest, BacktestConfig)
        assert isinstance(config.risk, RiskConfig)
        assert isinstance(config.portfolio, PortfolioConfig)
        assert isinstance(config.data, DataConfig)
        assert config.logging_level == "INFO"

    def test_update(self) -> None:
        config = Config()
        config.update(logging_level="DEBUG")
        assert config.logging_level == "DEBUG"

    def test_update_unknown_key_ignored(self) -> None:
        config = Config()
        config.update(nonexistent_attr="value")  # should not raise
        assert not hasattr(config, "nonexistent_attr")

    @pytest.mark.parametrize(
        "key,updates",
        [
            ("data", {"synthetic_days": 0}),
            ("data", {"synthetic_days": -5}),
            ("data", {"provider": ""}),
            ("data", {"default_interval": ""}),
            ("data", {"default_period": ""}),
            ("backtest", {"initial_capital": 0.0}),
            ("backtest", {"commission": 1.5}),
            ("risk", {"max_drawdown": -0.1}),
            ("risk", {"max_position_size": 0.0}),
            ("portfolio", {"max_positions": 0}),
            ("portfolio", {"min_position_size": 1.5}),
        ],
    )
    def test_update_rejects_invalid_nested_values(self, key: str, updates: dict[str, Any]) -> None:
        config = Config()
        with pytest.raises(ValueError, match="invalid"):
            config.update(**{key: updates})
        # a failed update leaves the sub-config untouched
        assert getattr(config, key) == getattr(Config(), key)

    def test_update_accepts_valid_nested_values(self) -> None:
        config = Config()
        config.update(data={"provider": "synthetic", "offline": True})
        assert config.data.provider == "synthetic"
        assert config.data.offline is True
        assert config.data.cache_dir == "./data/cache"
        config.update(backtest={"initial_capital": 50000.0, "commission": 0.002})
        assert config.backtest.initial_capital == 50000.0
        assert config.backtest.commission == 0.002
        config.update(risk={"max_position_size": 0.15})
        assert config.risk.max_position_size == 0.15
        config.update(portfolio={"max_positions": 10})
        assert config.portfolio.max_positions == 10

    def test_update_scalar_fields_still_work(self) -> None:
        config = Config()
        config.update(logging_level="DEBUG", output_dir="./out")
        assert config.logging_level == "DEBUG"
        assert config.output_dir == "./out"

    @pytest.mark.parametrize("key", ["data", "backtest", "risk", "portfolio"])
    @pytest.mark.parametrize("value", [5, [], None, "x"])
    def test_update_rejects_non_mapping_subconfigs(self, key: str, value: Any) -> None:
        config = Config()

        with pytest.raises(ValueError, match="expected mapping"):
            config.update(**{key: value})

        assert getattr(config, key) == getattr(Config(), key)

    @pytest.mark.parametrize(
        "key,value,match",
        [
            ("data", {"offline": 1}, "invalid config field DataConfig.offline"),
            ("data", {"provider": 123}, "invalid config field DataConfig.provider"),
            # Fractional max_positions is now rejected by PortfolioConfig
            # itself (mirroring periods_per_year), before Config.update's
            # field-type check runs.
            (
                "portfolio",
                {"max_positions": 20.5},
                "invalid max_positions: the value must be an integer",
            ),
        ],
    )
    def test_update_rejects_wrong_typed_nested_values(
        self, key: str, value: dict[str, Any], match: str
    ) -> None:
        config = Config()

        with pytest.raises(ValueError, match=match):
            config.update(**{key: value})

        assert getattr(config, key) == getattr(Config(), key)

    @pytest.mark.parametrize("key,value", [("logging_level", 123), ("output_dir", [])])
    def test_update_rejects_wrong_typed_scalar_values(self, key: str, value: Any) -> None:
        config = Config()

        with pytest.raises(ValueError, match=f"invalid config field Config.{key}"):
            config.update(**{key: value})

        assert getattr(config, key) == getattr(Config(), key)

    def test_update_nested_dict_without_merge_hooks_replaces_value(self) -> None:
        """If a nested sub-config lacks merge hooks, update falls back to setattr."""
        config = Config()
        original = config.data
        original.to_dict = None  # type: ignore[assignment, method-assign]
        replacement = {"provider": "synthetic"}

        config.update(data=replacement)

        assert config.data == replacement
        assert config.data is not original
        assert config.backtest == BacktestConfig()

    def test_yaml_round_trip(self) -> None:
        """to_yaml followed by from_yaml must reproduce the configuration."""
        config = Config(
            data=DataConfig(provider="yfinance", cache_dir="./cache"),
            backtest=BacktestConfig(initial_capital=50000.0, commission=0.002),
            risk=RiskConfig(max_position_size=0.15, max_drawdown=0.10),
            portfolio=PortfolioConfig(rebalance_frequency="weekly", max_positions=10),
            logging_level="DEBUG",
            output_dir="./out",
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "sub", "config.yaml")
            config.to_yaml(path)
            assert os.path.exists(path)

            loaded = Config.from_yaml(path)

        assert loaded.data == config.data
        assert loaded.backtest == config.backtest
        assert loaded.risk == config.risk
        assert loaded.portfolio == config.portfolio
        assert loaded.logging_level == config.logging_level
        assert loaded.output_dir == config.output_dir

    def test_yaml_output_is_plain_mapping(self) -> None:
        """Serialized YAML must not contain python/object tags."""
        config = Config()
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "config.yaml")
            config.to_yaml(path)
            with open(path) as f:
                content = f.read()
        assert "!!python/object" not in content
        assert "backtest:" in content

    def test_from_yaml_missing_file_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "missing.yaml")
            try:
                Config.from_yaml(path)
            except FileNotFoundError:
                return
            raise AssertionError("Expected FileNotFoundError")

    def test_from_yaml_invalid_content_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "config.yaml")
            with open(path, "w") as f:
                f.write("just: a\n  bad: [indent\n")
            try:
                Config.from_yaml(path)
            except (ValueError, TypeError, OSError):
                return
            raise AssertionError("Expected an error for malformed YAML")

    def test_from_yaml_unknown_keys_ignored(self) -> None:
        """Unknown top-level keys should not crash deserialization."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "config.yaml")
            with open(path, "w") as f:
                f.write(
                    "backtest:\n"
                    "  initial_capital: 100000.0\n"
                    "  commission: 0.001\n"
                    "  slippage: 0.0005\n"
                    "  risk_free_rate: 0.02\n"
                    "data:\n"
                    "  provider: yfinance\n"
                    "  cache_dir: ./data/cache\n"
                    "  default_interval: 1d\n"
                    "  default_period: 1y\n"
                    "risk:\n"
                    "  max_position_size: 0.1\n"
                    "  max_portfolio_risk: 0.02\n"
                    "  stop_loss_pct: 0.05\n"
                    "  take_profit_pct: 0.15\n"
                    "  max_drawdown: 0.2\n"
                    "portfolio:\n"
                    "  rebalance_frequency: monthly\n"
                    "  max_positions: 20\n"
                    "  min_position_size: 0.01\n"
                    "logging_level: INFO\n"
                    "output_dir: ./output\n"
                    "extra_unknown_key: ignored\n"
                )
            config = Config.from_yaml(path)
        assert config.backtest.initial_capital == 100000.0

    def test_from_yaml_non_mapping_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "config.yaml")
            with open(path, "w") as f:
                f.write("- item1\n- item2\n")
            try:
                Config.from_yaml(path)
            except ValueError:
                return
            raise AssertionError("Expected ValueError for non-mapping YAML")

    def test_filter_fields_non_dict_returns_empty(self) -> None:
        from quant_trading.config import settings

        result = settings._filter_fields(DataConfig, None)  # type: ignore[arg-type]
        assert result == {}
        result = settings._filter_fields(DataConfig, "not_a_dict")  # type: ignore[arg-type]

    def test_type_matches_accepts_unrecognized_annotation(self) -> None:
        """_type_matches returns True for annotations it does not recognize.

        The fallback at settings.py:136 accepts anything when the annotation is
        not one of the known primitives or a union, so custom class types (such
        as nested dataclass fields) do not raise during type checking.
        """
        from quant_trading.config import settings

        assert settings._type_matches(DataConfig, "anything") is True
        assert settings._type_matches(DataConfig, 123) is True
        assert settings._type_matches(DataConfig, None) is True

    def test_to_yaml_bare_filename(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """to_yaml with a bare filename skips directory creation (settings.py:96->98)."""
        config = Config()
        monkeypatch.chdir(tmp_path)
        config.to_yaml("bare_config.yaml")
        assert os.path.exists("bare_config.yaml")


class TestConfigFromYamlTypeChecking:
    """Tests that from_yaml rejects wrongly-typed values as ValueError."""

    def _write(self, tmp_path: Path, content: str) -> str:
        path = os.path.join(str(tmp_path), "config.yaml")
        with open(path, "w") as f:
            f.write(content)
        return path

    def test_float_field_rejects_string(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, "backtest:\n  initial_capital: abc\n")
        with pytest.raises(ValueError, match="invalid config field"):
            Config.from_yaml(path)

    def test_int_is_valid_for_float_field(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, "backtest:\n  initial_capital: 50000\n")
        config = Config.from_yaml(path)
        assert config.backtest.initial_capital == 50000.0

    def test_float_is_not_valid_for_int_field(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, "portfolio:\n  max_positions: 20.5\n")
        with pytest.raises(ValueError, match="invalid config field"):
            Config.from_yaml(path)

    def test_bool_is_not_valid_for_int_field(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, "backtest:\n  periods_per_year: true\n")
        with pytest.raises(ValueError, match="invalid config field"):
            Config.from_yaml(path)

    def test_int_is_not_valid_for_bool_field(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, "data:\n  offline: 1\n")
        with pytest.raises(ValueError, match="invalid config field"):
            Config.from_yaml(path)

    def test_bool_is_valid_for_bool_field(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, "data:\n  offline: true\n")
        config = Config.from_yaml(path)
        assert config.data.offline is True

    def test_none_is_valid_for_optional_str_field(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, "data:\n  alphavantage_api_key: null\n")
        config = Config.from_yaml(path)
        assert config.data.alphavantage_api_key is None

    def test_string_is_not_valid_for_optional_str_field(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, "data:\n  alphavantage_api_key: 123\n")
        with pytest.raises(ValueError, match="invalid config field"):
            Config.from_yaml(path)

    def test_top_level_field_is_checked(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, "logging_level: 123\n")
        with pytest.raises(ValueError, match="invalid config field"):
            Config.from_yaml(path)

    def test_unknown_keys_still_ignored_when_types_valid(self, tmp_path: Path) -> None:
        path = self._write(
            tmp_path, "backtest:\n  initial_capital: 100000.0\n  bogus_key: ignored\n"
        )
        config = Config.from_yaml(path)
        assert config.backtest.initial_capital == 100000.0


class TestDataConfigSerialization:
    """Tests for DataConfig.to_dict / from_dict round-trips."""

    def test_to_dict_contains_all_fields(self) -> None:
        config = DataConfig(provider="synthetic", offline=True, synthetic_days=100)
        assert config.to_dict() == {
            "provider": "synthetic",
            "cache_dir": "./data/cache",
            "default_interval": "1d",
            "default_period": "1y",
            "offline": True,
            "synthetic_days": 100,
            "synthetic_seed": 42,
            "synthetic_end_date": None,
            "alphavantage_api_key": None,
            "polygon_api_key": None,
            "finnhub_api_key": None,
            "tiingo_api_key": None,
        }

    def test_round_trip(self) -> None:
        config = DataConfig(
            provider="alphavantage",
            cache_dir="./cache",
            synthetic_seed=7,
            alphavantage_api_key="demo",
        )
        assert DataConfig.from_dict(config.to_dict()) == config

    def test_missing_keys_use_defaults(self) -> None:
        assert DataConfig.from_dict({}) == DataConfig()

    def test_extra_keys_ignored(self) -> None:
        restored = DataConfig.from_dict({"provider": "yfinance", "bogus": 1, "another": "x"})
        assert restored.provider == "yfinance"
        assert not hasattr(restored, "bogus")


class TestDataConfigSyntheticEndDateSerialization:
    """Regression tests for synthetic_end_date round-trips."""

    def test_round_trip_with_synthetic_end_date(self) -> None:
        from datetime import datetime

        config = DataConfig(synthetic_end_date=datetime(2024, 6, 1, 12, 30))
        restored = DataConfig.from_dict(config.to_dict())
        assert restored == config
        assert restored.synthetic_end_date == datetime(2024, 6, 1, 12, 30)

    def test_to_dict_emits_iso_string(self) -> None:
        from datetime import datetime

        d = DataConfig(synthetic_end_date=datetime(2024, 6, 1)).to_dict()
        assert d["synthetic_end_date"] == "2024-06-01T00:00:00"

    def test_from_dict_parses_iso_string(self) -> None:
        from datetime import datetime

        restored = DataConfig.from_dict({"synthetic_end_date": "2024-06-01T00:00:00"})
        assert restored.synthetic_end_date == datetime(2024, 6, 1)

    def test_config_update_merges_synthetic_end_date(self) -> None:
        from datetime import datetime

        from quant_trading.config.settings import Config

        config = Config()
        config.update(data={"synthetic_end_date": "2024-06-01T00:00:00"})
        assert config.data.synthetic_end_date == datetime(2024, 6, 1)

    def test_yaml_round_trip_with_synthetic_end_date(self, tmp_path: Path) -> None:
        from datetime import datetime

        from quant_trading.config.settings import Config

        config = Config(data=DataConfig(synthetic_end_date=datetime(2024, 6, 1)))
        path = tmp_path / "config.yaml"
        config.to_yaml(str(path))
        loaded = Config.from_yaml(str(path))
        assert loaded.data.synthetic_end_date == datetime(2024, 6, 1)

    @pytest.mark.parametrize(
        "date_str,expected",
        [
            ("2024-06-01T00:00:00", datetime(2024, 6, 1)),
            ("2024-06-01 00:00:00", datetime(2024, 6, 1)),
            ("2024-06-01", datetime(2024, 6, 1)),
            ("2024-12-31T23:59:59", datetime(2024, 12, 31, 23, 59, 59)),
        ],
    )
    def test_yaml_accepts_manual_iso_date_strings(
        self, tmp_path: Path, date_str: str, expected: datetime
    ) -> None:
        """Manually written ISO date strings in YAML are parsed to datetime objects.

        This tests that users can write config files with ISO date strings like
        ``2024-06-01T00:00:00`` or ``2024-06-01`` and they are correctly converted.
        """
        from quant_trading.config.settings import Config

        path = tmp_path / "config.yaml"
        path.write_text(f'data:\n  synthetic_end_date: "{date_str}"\n')
        loaded = Config.from_yaml(str(path))
        assert loaded.data.synthetic_end_date == expected

    def test_yaml_rejects_invalid_date_string(self, tmp_path: Path) -> None:
        """Invalid date strings in YAML raise a clear ValueError."""
        from quant_trading.config.settings import Config

        path = tmp_path / "config.yaml"
        path.write_text('data:\n  synthetic_end_date: "not-a-date"\n')
        with pytest.raises(ValueError, match="Invalid isoformat string"):
            Config.from_yaml(str(path))


class TestBacktestConfigSerialization:
    """Tests for BacktestConfig.to_dict / from_dict round-trips."""

    def test_to_dict_contains_all_fields(self) -> None:
        config = BacktestConfig(initial_capital=50000.0, commission=0.002)
        d = config.to_dict()
        assert d["initial_capital"] == 50000.0
        assert d["commission"] == 0.002
        assert d["periods_per_year"] == 252
        assert d["enable_stop_exits"] is False

    def test_round_trip(self) -> None:
        config = BacktestConfig(
            initial_capital=50000.0,
            commission=0.002,
            periods_per_year=12,
            enable_stop_exits=True,
        )
        assert BacktestConfig.from_dict(config.to_dict()) == config

    def test_int_values_coerced_to_float(self) -> None:
        restored = BacktestConfig.from_dict({"initial_capital": 50000, "slippage": 0})
        assert restored.initial_capital == 50000.0
        assert restored.slippage == 0.0

    def test_missing_keys_use_defaults(self) -> None:
        assert BacktestConfig.from_dict({}) == BacktestConfig()

    def test_extra_keys_ignored(self) -> None:
        restored = BacktestConfig.from_dict({"initial_capital": 1000, "bogus": 1})
        assert restored.initial_capital == 1000.0
        assert not hasattr(restored, "bogus")


class TestRiskConfigSerialization:
    """Tests for RiskConfig.to_dict / from_dict round-trips."""

    def test_round_trip(self) -> None:
        config = RiskConfig(max_position_size=0.15, max_drawdown=0.10, max_leverage=2.0)
        assert RiskConfig.from_dict(config.to_dict()) == config

    def test_missing_keys_use_defaults(self) -> None:
        assert RiskConfig.from_dict({}) == RiskConfig()

    def test_extra_keys_ignored(self) -> None:
        restored = RiskConfig.from_dict({"max_drawdown": 0.5, "bogus": 1})
        assert restored.max_drawdown == 0.5
        assert not hasattr(restored, "bogus")


class TestPortfolioConfigSerialization:
    """Tests for PortfolioConfig.to_dict / from_dict round-trips."""

    def test_round_trip(self) -> None:
        config = PortfolioConfig(rebalance_frequency="weekly", max_positions=10)
        assert PortfolioConfig.from_dict(config.to_dict()) == config

    def test_missing_keys_use_defaults(self) -> None:
        assert PortfolioConfig.from_dict({}) == PortfolioConfig()

    def test_extra_keys_ignored(self) -> None:
        restored = PortfolioConfig.from_dict({"max_positions": 10, "bogus": 1})
        assert restored.max_positions == 10
        assert restored.rebalance_frequency == "monthly"
        assert not hasattr(restored, "bogus")


class TestConfigSerialization:
    """Tests for Config.to_dict / from_dict round-trips."""

    def test_to_dict_nests_sub_configs(self) -> None:
        config = Config(logging_level="DEBUG")
        d = config.to_dict()
        assert set(d) == {
            "data",
            "backtest",
            "risk",
            "portfolio",
            "logging_level",
            "output_dir",
        }
        assert d["logging_level"] == "DEBUG"
        assert d["data"]["provider"] == "yfinance"
        assert d["backtest"]["initial_capital"] == 100000.0

    def test_round_trip(self) -> None:
        config = Config(
            data=DataConfig(provider="synthetic", offline=True),
            backtest=BacktestConfig(initial_capital=50000.0),
            risk=RiskConfig(max_position_size=0.15),
            portfolio=PortfolioConfig(max_positions=10),
            logging_level="DEBUG",
            output_dir="./out",
        )
        assert Config.from_dict(config.to_dict()) == config

    def test_missing_keys_use_defaults(self) -> None:
        assert Config.from_dict({}) == Config()

    def test_missing_sub_configs_use_defaults(self) -> None:
        restored = Config.from_dict({"data": {"provider": "synthetic"}})
        assert restored.data.provider == "synthetic"
        assert restored.backtest == BacktestConfig()
        assert restored.risk == RiskConfig()
        assert restored.portfolio == PortfolioConfig()
        assert restored.logging_level == "INFO"
        assert restored.output_dir == "./output"

    def test_extra_keys_ignored(self) -> None:
        restored = Config.from_dict({"logging_level": "DEBUG", "unknown": 1})
        assert restored.logging_level == "DEBUG"
        assert not hasattr(restored, "unknown")


class TestConfigNestedDictConstruction:
    """``Config`` must accept mappings for nested fields, matching ``update``."""

    @staticmethod
    def _from_nested(nested: dict[str, Any]) -> Config:
        return Config(**nested)

    @pytest.mark.parametrize(
        "field,sub_fields",
        [
            ("data", {"provider": "synthetic", "offline": True}),
            ("backtest", {"initial_capital": 50000.0, "commission": 0.0}),
            ("risk", {"max_position_size": 0.25, "max_leverage": 2.0}),
            ("portfolio", {"max_positions": 3, "rebalance_frequency": "weekly"}),
        ],
    )
    def test_constructor_normalizes_nested_mapping(
        self, field: str, sub_fields: dict[str, Any]
    ) -> None:
        config = self._from_nested({field: sub_fields})
        assert (
            type(getattr(config, field)).__name__
            == {
                "data": "DataConfig",
                "backtest": "BacktestConfig",
                "risk": "RiskConfig",
                "portfolio": "PortfolioConfig",
            }[field]
        )
        for key, value in sub_fields.items():
            assert getattr(getattr(config, field), key) == value

    def test_to_dict_then_reconstruct_via_dunder_kwargs(self) -> None:
        config = Config(
            data=DataConfig(provider="synthetic"),
            backtest=BacktestConfig(initial_capital=50000.0),
            risk=RiskConfig(max_position_size=0.25),
            portfolio=PortfolioConfig(max_positions=3),
            logging_level="DEBUG",
            output_dir="./out",
        )
        restored = Config(**config.to_dict())
        assert restored == config

    def test_yaml_mapping_then_reconstruct_via_dunder_kwargs(self) -> None:
        config = Config(
            data=DataConfig(provider="synthetic", offline=True),
            backtest=BacktestConfig(initial_capital=25000.0),
            risk=RiskConfig(max_position_size=0.2),
            portfolio=PortfolioConfig(max_positions=4),
        )
        path = os.path.join(tempfile.mkdtemp(), "config.yaml")
        config.to_yaml(path)
        restored = Config(**yaml.safe_load(Path(path).read_text()))
        assert restored == config

    def test_nested_mapping_round_trips_through_serialization(self) -> None:
        config = self._from_nested(
            {"backtest": {"initial_capital": 50000.0}, "risk": {"max_leverage": 2.0}}
        )
        assert Config.from_dict(config.to_dict()) == config
        path = os.path.join(tempfile.mkdtemp(), "config.yaml")
        config.to_yaml(path)
        assert Config.from_yaml(path) == config

    def test_wrong_nested_type_rejected(self) -> None:
        with pytest.raises(TypeError, match=r"invalid config field Config.backtest:"):
            Config(backtest=5)  # type: ignore[arg-type]
        with pytest.raises(TypeError, match=r"invalid config field Config.data:"):
            Config(data="synthetic")  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        "field,sub_fields",
        [
            ("data", {"provider": "synthetic", "offline": True}),
            ("backtest", {"initial_capital": 50000.0, "commission": 0.0}),
            ("risk", {"max_position_size": 0.25, "max_leverage": 2.0}),
            ("portfolio", {"max_positions": 3, "rebalance_frequency": "weekly"}),
        ],
    )
    def test_mapping_proxy_nested_mapping_normalizes(
        self, field: str, sub_fields: dict[str, object]
    ) -> None:
        """Non-dict mappings (e.g. MappingProxyType) are accepted and normalized."""
        nested = cast(dict[str, Any], {field: MappingProxyType(sub_fields)})
        config = Config(**nested)
        expected_type = {
            "data": "DataConfig",
            "backtest": "BacktestConfig",
            "risk": "RiskConfig",
            "portfolio": "PortfolioConfig",
        }[field]
        assert type(getattr(config, field)).__name__ == expected_type
        for key, value in sub_fields.items():
            assert getattr(getattr(config, field), key) == value
        assert Config(**config.to_dict()) == config


class TestConfigPlainTypeCoercion:
    """Config dataclasses coerce validated numerics to plain ``int``/``float``.

    ``__post_init__`` historically validated ``numbers.Real`` inputs without
    coercing them, so ``np.int64``/``np.float32``/``Fraction`` values stayed
    in fields declared ``int``/``float`` and broke
    ``json.dumps(config.to_dict())``; oversized ``Real`` inputs leaked
    ``OverflowError`` from ``math.isfinite`` instead of the documented
    ``ValueError``.
    """

    @pytest.mark.parametrize(
        "field,value,expected",
        [
            ("initial_capital", np.int64(1000), 1000.0),
            ("initial_capital", np.int32(1000), 1000.0),
            ("initial_capital", np.float32(1000.0), 1000.0),
            ("initial_capital", Fraction(1000, 1), 1000.0),
            ("initial_capital", 1000, 1000.0),
            ("commission", np.float32(0.5), 0.5),
            ("commission", np.float64(0.5), 0.5),
            ("commission", Fraction(1, 2), 0.5),
            ("commission", np.int64(1), 1.0),
            ("commission", np.int64(0), 0.0),
            ("slippage", np.float32(0.5), 0.5),
            ("slippage", Fraction(1, 2), 0.5),
            ("risk_free_rate", np.float32(0.5), 0.5),
            ("risk_free_rate", Fraction(1, 50), 0.02),
            ("risk_free_rate", np.int64(0), 0.0),
        ],
    )
    def test_backtest_float_fields_coerced_to_plain_float(
        self, field: str, value: Any, expected: float
    ) -> None:
        config = BacktestConfig(**{field: value})
        coerced = getattr(config, field)
        assert type(coerced) is float
        assert coerced == expected
        json.dumps(config.to_dict())

    @pytest.mark.parametrize("value", [np.int64(252), Fraction(252, 1), 252.0, np.float32(252.0)])
    def test_backtest_periods_per_year_coerced_to_plain_int(self, value: Any) -> None:
        config = BacktestConfig(periods_per_year=value)
        assert type(config.periods_per_year) is int
        assert config.periods_per_year == 252

    def test_risk_config_coerces_all_float_fields_to_plain_float(self) -> None:
        config = RiskConfig(
            max_position_size=cast(float, np.float32(0.5)),
            max_portfolio_risk=Fraction(1, 2),  # type: ignore[arg-type]
            stop_loss_pct=cast(float, np.int64(0)),
            take_profit_pct=Fraction(1, 1),  # type: ignore[arg-type]
            max_drawdown=cast(float, np.float32(0.5)),
            max_leverage=cast(float, np.int64(2)),
            trailing_stop_pct=np.float64(0.5),
            trailing_stop_activation_pct=Fraction(0, 1),  # type: ignore[arg-type]
        )
        for field_name, field_value in config.to_dict().items():
            assert type(field_value) is float, field_name
        assert config.max_leverage == 2.0
        json.dumps(config.to_dict())
        assert RiskConfig.from_dict(config.to_dict()) == config

    @pytest.mark.parametrize(
        "value,expected",
        [(np.int64(5), 5), (Fraction(5, 1), 5), (5.0, 5), (np.float32(5.0), 5)],
    )
    def test_portfolio_max_positions_coerced_to_plain_int(self, value: Any, expected: int) -> None:
        config = PortfolioConfig(max_positions=value)
        assert type(config.max_positions) is int
        assert config.max_positions == expected

    @pytest.mark.parametrize(
        "value,expected",
        [(np.float32(0.5), 0.5), (Fraction(1, 2), 0.5), (np.int64(1), 1.0), (0, 0.0)],
    )
    def test_portfolio_min_position_size_coerced_to_plain_float(
        self, value: Any, expected: float
    ) -> None:
        config = PortfolioConfig(min_position_size=value)
        assert type(config.min_position_size) is float
        assert config.min_position_size == expected
        json.dumps(config.to_dict())

    @pytest.mark.parametrize(
        "value", [np.int64(10), np.uint64(10), Fraction(10, 1), 10.0, np.float32(10.0)]
    )
    def test_data_synthetic_days_coerced_to_plain_int(self, value: Any) -> None:
        config = DataConfig(synthetic_days=value)
        assert type(config.synthetic_days) is int
        assert config.synthetic_days == 10
        json.dumps(config.to_dict())

    @pytest.mark.parametrize(
        "value", [np.int64(42), np.uint64(42), Fraction(42, 1), 42.0, np.float32(42.0)]
    )
    def test_data_synthetic_seed_coerced_to_plain_int(self, value: Any) -> None:
        config = DataConfig(synthetic_seed=value)
        assert type(config.synthetic_seed) is int
        assert config.synthetic_seed == 42

    @pytest.mark.parametrize(
        "config_class,field,value",
        [
            (DataConfig, "synthetic_days", 10.5),
            (DataConfig, "synthetic_days", Fraction(21, 2)),
            (DataConfig, "synthetic_days", np.float32(10.5)),
            (DataConfig, "synthetic_seed", 42.5),
            (PortfolioConfig, "max_positions", 5.5),
            (PortfolioConfig, "max_positions", Fraction(11, 2)),
        ],
    )
    def test_fractional_int_fields_rejected(
        self, config_class: Any, field: str, value: Any
    ) -> None:
        with pytest.raises(ValueError, match=f"invalid {field}: the value must be an integer"):
            config_class(**{field: value})

    @pytest.mark.parametrize(
        "config_class,field,value,fragment",
        [
            (BacktestConfig, "initial_capital", 10**400, "positive and finite"),
            (BacktestConfig, "initial_capital", Fraction(10**400, 1), "positive and finite"),
            (BacktestConfig, "commission", Fraction(10**400, 1), "range [0, 1] and finite"),
            (BacktestConfig, "slippage", -(10**400), "range [0, 1] and finite"),
            (BacktestConfig, "risk_free_rate", 10**400, "the value must be finite"),
            (BacktestConfig, "periods_per_year", 10**400, "at least 1 and finite"),
            (RiskConfig, "max_drawdown", Fraction(10**400, 1), "range [0, 1] and finite"),
            (RiskConfig, "max_leverage", 10**400, "positive and finite"),
            (PortfolioConfig, "max_positions", 10**400, "at least 1 and finite"),
            (PortfolioConfig, "min_position_size", 10**400, "in the range [0, 1]"),
            (PortfolioConfig, "min_position_size", Fraction(10**400, 1), "in the range [0, 1]"),
            (DataConfig, "synthetic_days", 10**400, "at least 1 and finite"),
            (DataConfig, "synthetic_seed", Fraction(10**400, 1), "between 0 and 4294967295"),
        ],
    )
    def test_oversized_real_raises_value_error_not_overflow_error(
        self, config_class: Any, field: str, value: Any, fragment: str
    ) -> None:
        with pytest.raises(ValueError) as excinfo:
            config_class(**{field: value})
        message = str(excinfo.value)
        assert message.startswith(f"invalid {field}: ")
        assert fragment in message

    @pytest.mark.parametrize(
        "config_class,field,value",
        [
            (BacktestConfig, "initial_capital", Decimal(1000)),
            (BacktestConfig, "commission", Decimal("0.1")),
            (BacktestConfig, "risk_free_rate", Decimal("0.02")),
            (RiskConfig, "max_drawdown", Decimal("0.1")),
            (RiskConfig, "max_leverage", Decimal(2)),
            (PortfolioConfig, "max_positions", Decimal(5)),
            (PortfolioConfig, "min_position_size", Decimal("0.5")),
            (DataConfig, "synthetic_days", Decimal(10)),
            (DataConfig, "synthetic_seed", Decimal(42)),
        ],
    )
    def test_decimal_stays_rejected(self, config_class: Any, field: str, value: Any) -> None:
        """Decimal is not a ``numbers.Real``, so it stays rejected (unlike
        Fraction, which coerces) — including for ``min_position_size``,
        whose bare range comparison previously accepted it."""
        with pytest.raises(ValueError, match=f"invalid {field}:"):
            config_class(**{field: value})

    @pytest.mark.parametrize(
        "config_class,field,value",
        [
            (PortfolioConfig, "min_position_size", True),
            (PortfolioConfig, "min_position_size", False),
            (PortfolioConfig, "min_position_size", np.bool_(True)),
            (PortfolioConfig, "min_position_size", "0.5"),
            (PortfolioConfig, "min_position_size", None),
            (PortfolioConfig, "min_position_size", float("nan")),
            (PortfolioConfig, "min_position_size", float("inf")),
            (BacktestConfig, "initial_capital", np.bool_(True)),
            (BacktestConfig, "commission", "0.5"),
            (RiskConfig, "max_drawdown", np.bool_(False)),
            (DataConfig, "synthetic_days", np.bool_(True)),
            (DataConfig, "synthetic_seed", "42"),
        ],
    )
    def test_bool_str_none_and_non_finite_rejections_preserved(
        self, config_class: Any, field: str, value: Any
    ) -> None:
        with pytest.raises(ValueError, match=f"invalid {field}:"):
            config_class(**{field: value})

    def test_from_dict_and_config_json_round_trip(self) -> None:
        config = Config(
            data=DataConfig(synthetic_days=np.int64(10), synthetic_seed=Fraction(42, 1)),  # type: ignore[arg-type]
            backtest=BacktestConfig(
                initial_capital=cast(float, np.int64(1000)),
                commission=Fraction(1, 2),  # type: ignore[arg-type]
                periods_per_year=cast(int, np.int64(252)),
            ),
            risk=RiskConfig(
                max_drawdown=cast(float, np.float32(0.5)), max_leverage=cast(float, np.int64(2))
            ),
            portfolio=PortfolioConfig(max_positions=np.int64(5), min_position_size=Fraction(1, 2)),  # type: ignore[arg-type]
        )
        restored = Config.from_dict(json.loads(json.dumps(config.to_dict())))
        assert restored == config
        assert type(restored.backtest.initial_capital) is float
        assert type(restored.data.synthetic_days) is int
        assert type(restored.portfolio.max_positions) is int
        assert type(restored.portfolio.min_position_size) is float


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-v"])
