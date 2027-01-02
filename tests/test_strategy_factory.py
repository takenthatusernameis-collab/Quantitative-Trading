"""Tests for the strategy factory and registry."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies import (
    BollingerBandsStrategy,
    MACDStrategy,
    MovingAverageCrossover,
    RSIStrategy,
    Signal,
    Strategy,
    available_strategies,
    create_strategy,
    get_available_strategies,
    get_registry,
    get_strategy,
    get_strategy_factory,
    list_strategies,
    register_strategy,
    strategy_keys,
)
from quant_trading.strategies.factory import StrategyRegistry


class DummyStrategy(Strategy):
    """Minimal concrete strategy for registry tests."""

    def __init__(self, name: str = "Dummy", factor: float = 1.0) -> None:
        super().__init__(name, {"factor": factor})
        self.factor = factor

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        return []


class OtherStrategy(Strategy):
    """Second concrete strategy for overwrite tests."""

    def __init__(self, name: str = "Other") -> None:
        super().__init__(name)

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        return []


class TestStrategyRegistry:
    """Tests for StrategyRegistry using isolated instances."""

    def test_register_and_get(self) -> None:
        registry = StrategyRegistry()
        registry.register("dummy", DummyStrategy)
        assert registry.get("dummy") is DummyStrategy

    def test_register_with_aliases(self) -> None:
        registry = StrategyRegistry()
        registry.register("dummy", DummyStrategy, aliases=["d", "dummy_s"])
        assert registry.get("dummy") is DummyStrategy
        assert registry.get("d") is DummyStrategy
        assert registry.get("dummy_s") is DummyStrategy

    def test_register_non_strategy_raises_typeerror(self) -> None:
        registry = StrategyRegistry()
        with pytest.raises(TypeError, match="must be a subclass of Strategy"):
            registry.register("bad", dict)  # type: ignore[arg-type]

    def test_get_unknown_returns_none(self) -> None:
        registry = StrategyRegistry()
        assert registry.get("missing") is None

    def test_get_all_returns_copy(self) -> None:
        registry = StrategyRegistry()
        registry.register("dummy", DummyStrategy)
        all_strategies = registry.get_all()
        all_strategies["injected"] = OtherStrategy
        assert "injected" not in registry.get_all()

    def test_keys_includes_aliases(self) -> None:
        registry = StrategyRegistry()
        registry.register("dummy", DummyStrategy, aliases=["d"])
        assert set(registry.keys()) == {"dummy", "d"}

    def test_primary_keys_excludes_aliases(self) -> None:
        registry = StrategyRegistry()
        registry.register("dummy", DummyStrategy, aliases=["d"])
        assert registry.primary_keys() == ["dummy"]

    def test_unregister_removes_key_and_aliases(self) -> None:
        registry = StrategyRegistry()
        registry.register("dummy", DummyStrategy, aliases=["d"])
        registry.unregister("dummy")
        assert registry.get("dummy") is None
        assert registry.get("d") is None
        assert registry.primary_keys() == []

    def test_unregister_unknown_is_noop(self) -> None:
        registry = StrategyRegistry()
        registry.register("dummy", DummyStrategy)
        registry.unregister("missing")
        assert registry.get("dummy") is DummyStrategy

    def test_reregister_overwrites(self) -> None:
        registry = StrategyRegistry()
        registry.register("dummy", DummyStrategy, aliases=["d"])
        registry.register("dummy", OtherStrategy)
        assert registry.get("dummy") is OtherStrategy
        # Stale alias from the first registration remains pointing to the key
        assert registry.get("d") is OtherStrategy

    def test_create_instantiates_with_kwargs(self) -> None:
        registry = StrategyRegistry()
        registry.register("dummy", DummyStrategy)
        strategy = registry.create("dummy", name="Custom", factor=2.5)
        assert isinstance(strategy, DummyStrategy)
        assert strategy.name == "Custom"
        assert strategy.factor == 2.5

    def test_create_via_alias(self) -> None:
        registry = StrategyRegistry()
        registry.register("dummy", DummyStrategy, aliases=["d"])
        assert isinstance(registry.create("d"), DummyStrategy)

    def test_create_unknown_raises_valueerror(self) -> None:
        registry = StrategyRegistry()
        registry.register("dummy", DummyStrategy)
        with pytest.raises(ValueError, match="Unknown strategy: missing"):
            registry.create("missing")

    def test_create_error_message_lists_available(self) -> None:
        registry = StrategyRegistry()
        registry.register("dummy", DummyStrategy)
        registry.register("other", OtherStrategy)
        with pytest.raises(ValueError, match="Available: \\['dummy', 'other'\\]"):
            registry.create("missing")

    def test_register_alias_colliding_with_primary_key_raises(self) -> None:
        registry = StrategyRegistry()
        registry.register("alpha", DummyStrategy)
        with pytest.raises(ValueError, match="alias 'alpha' collides with primary key 'alpha'"):
            registry.register("beta", OtherStrategy, aliases=["alpha"])
        # The failed registration must not mutate the registry.
        assert registry.get("beta") is None
        assert registry.get("alpha") is DummyStrategy

    def test_register_alias_claimed_by_another_strategy_raises(self) -> None:
        registry = StrategyRegistry()
        registry.register("alpha", DummyStrategy, aliases=["shared"])
        with pytest.raises(
            ValueError, match="alias 'shared' already registered for primary key 'alpha'"
        ):
            registry.register("beta", OtherStrategy, aliases=["shared"])
        assert registry.get("beta") is None
        assert registry.get("shared") is DummyStrategy

    def test_register_alias_equals_primary_key_raises(self) -> None:
        registry = StrategyRegistry()
        with pytest.raises(ValueError, match="alias 'alpha' duplicates primary key 'alpha'"):
            registry.register("alpha", DummyStrategy, aliases=["alpha"])
        assert registry.get("alpha") is None

    def test_register_reclaiming_own_alias_is_idempotent(self) -> None:
        registry = StrategyRegistry()
        registry.register("alpha", DummyStrategy, aliases=["shared"])
        registry.register("alpha", OtherStrategy, aliases=["shared"])
        assert registry.get("alpha") is OtherStrategy
        assert registry.get("shared") is OtherStrategy

    def test_register_primary_key_colliding_with_alias_of_another_raises(self) -> None:
        """A new primary key must not be an alias of another strategy.

        Registering ``"moving_average"`` as a primary key when it is already
        an alias of ``"ma"`` used to silently succeed: the key was added to
        ``_strategies`` while ``_aliases`` still mapped it to ``"ma"``, so
        ``get`` returned the original class, ``primary_keys`` listed a
        phantom key, and ``keys()`` emitted a duplicate.
        """
        registry = StrategyRegistry()
        registry.register("ma", DummyStrategy, aliases=["moving_average"])
        with pytest.raises(
            ValueError,
            match=r"primary key 'moving_average' collides with alias of primary key 'ma'",
        ):
            registry.register("moving_average", OtherStrategy)
        # The failed registration must not mutate the registry.
        assert registry.get("moving_average") is DummyStrategy
        assert registry.get("ma") is DummyStrategy
        assert registry.primary_keys() == ["ma"]
        assert registry.keys() == ["ma", "moving_average"]

    def test_aliases_for_unknown_key_returns_empty(self) -> None:
        registry = StrategyRegistry()
        assert registry.aliases_for("nope") == []

    def test_aliases_for_registered_key_without_aliases_returns_empty(self) -> None:
        registry = StrategyRegistry()
        registry.register("dummy", DummyStrategy)
        assert registry.aliases_for("dummy") == []

    def test_aliases_for_returns_sorted_aliases(self) -> None:
        registry = StrategyRegistry()
        registry.register("dummy", DummyStrategy, aliases=["zeta", "alpha"])
        assert registry.aliases_for("dummy") == ["alpha", "zeta"]

    def test_aliases_for_accepts_alias_and_resolves_to_primary(self) -> None:
        registry = StrategyRegistry()
        registry.register("dummy", DummyStrategy, aliases=["d"])
        assert registry.aliases_for("d") == ["d"]


class TestGlobalRegistry:
    """Tests for the module-level global registry functions."""

    def test_builtin_strategies_registered(self) -> None:
        strategies = list_strategies()
        assert strategies["ma"] is MovingAverageCrossover
        assert strategies["rsi"] is RSIStrategy
        assert strategies["bb"] is BollingerBandsStrategy
        assert strategies["macd"] is MACDStrategy

    def test_builtin_aliases_resolve(self) -> None:
        assert get_strategy("moving_average") is MovingAverageCrossover
        assert get_strategy("ma_crossover") is MovingAverageCrossover
        assert get_strategy("rsi_mean_reversion") is RSIStrategy
        assert get_strategy("bollinger_bands") is BollingerBandsStrategy
        assert get_strategy("bollinger") is BollingerBandsStrategy
        assert get_strategy("macd_crossover") is MACDStrategy

    def test_strategy_keys_include_builtins_and_aliases(self) -> None:
        keys = strategy_keys()
        for key in ("ma", "rsi", "bb", "macd", "moving_average", "bollinger"):
            assert key in keys

    def test_strategy_keys_are_unique(self) -> None:
        """``strategy_keys()`` must not contain duplicates.

        A duplicate arises when a primary key is also listed as one of its own
        aliases (e.g. ``register_strategy("ichimoku", ..., aliases=["ichimoku"])``).
        The primary key is then emitted twice, so callers that iterate the list
        (such as the CLI's combined mode) run the same strategy twice.
        """
        keys = strategy_keys()
        duplicates = sorted({k for k in keys if keys.count(k) > 1})
        assert duplicates == [], f"duplicate strategy keys: {duplicates}"

    def test_no_alias_collides_with_a_primary_key(self) -> None:
        """An alias must not shadow a primary key of another strategy.

        If an alias resolves to a primary key that is also a primary key, the
        alias silently overwrites the primary in ``_aliases`` and the primary
        key's own class becomes unreachable through the alias.
        """
        registry = get_registry()
        primaries = set(registry.primary_keys())
        offenders = sorted(set(registry._aliases) & primaries)
        assert offenders == [], f"aliases colliding with primary keys: {offenders}"

    def test_get_strategy_unknown_returns_none(self) -> None:
        assert get_strategy("not_a_real_strategy") is None

    def test_create_strategy_builtin(self) -> None:
        strategy = create_strategy("ma", fast_period=5, slow_period=20)
        assert isinstance(strategy, MovingAverageCrossover)
        assert strategy.fast_period == 5
        assert strategy.slow_period == 20

    def test_create_strategy_default_parameters(self) -> None:
        strategy = create_strategy("rsi")
        assert isinstance(strategy, RSIStrategy)
        assert strategy.period == 14

    def test_register_strategy_roundtrip(self) -> None:
        key = "test_unique_strategy_key"
        try:
            register_strategy(key, DummyStrategy, aliases=["test_unique_alias"])
            assert get_strategy(key) is DummyStrategy
            assert get_strategy("test_unique_alias") is DummyStrategy
            instance = create_strategy(key, name="Roundtrip", factor=3.0)
            assert isinstance(instance, DummyStrategy)
            assert instance.name == "Roundtrip"
        finally:
            get_registry().unregister(key)
        assert get_strategy(key) is None
        assert get_strategy("test_unique_alias") is None

    def test_get_registry_is_global_instance(self) -> None:
        registry = get_registry()
        assert isinstance(registry, StrategyRegistry)
        assert registry is get_registry()
        assert registry.get("ma") is MovingAverageCrossover

    def test_create_strategy_unknown_raises(self) -> None:
        with pytest.raises(ValueError, match="Unknown strategy"):
            create_strategy("not_a_real_strategy")


class TestStrategyConvenienceHelpers:
    """Tests for the convenience helpers exported by the strategies package."""

    def test_get_available_strategies_returns_the_registered_strategies(self) -> None:
        assert get_available_strategies() == list_strategies()
        assert get_available_strategies()["ma"] is MovingAverageCrossover

    def test_available_strategies_returns_the_registered_strategies(self) -> None:
        assert available_strategies() == list_strategies()

    def test_get_strategy_factory_returns_the_global_registry(self) -> None:
        assert get_strategy_factory() is get_registry()


class TestStrategyFromConfig:
    """Tests for Strategy.from_config, which delegates to the factory."""

    def test_from_config_creates_strategy(self) -> None:
        config = {
            "type": "ma",
            "name": "MyCrossover",
            "parameters": {"fast_period": 5, "slow_period": 15},
        }
        strategy = Strategy.from_config(config)
        assert isinstance(strategy, MovingAverageCrossover)
        assert strategy.name == "MyCrossover"
        assert strategy.fast_period == 5
        assert strategy.slow_period == 15

    def test_from_config_defaults_name_to_type(self) -> None:
        strategy = Strategy.from_config({"type": "bb", "parameters": {}})
        assert isinstance(strategy, BollingerBandsStrategy)
        assert strategy.name == "bb"

    def test_from_config_missing_type_raises(self) -> None:
        with pytest.raises(ValueError, match="must contain 'type'"):
            Strategy.from_config({"parameters": {}})

    def test_from_config_unknown_type_raises(self) -> None:
        with pytest.raises(ValueError, match="Unknown strategy"):
            Strategy.from_config({"type": "not_a_real_strategy"})


class TestStrategyBase:
    """Tests for the Strategy base class (base.py)."""

    def test_generate_signals_abstract_body_executed(self) -> None:
        """A subclass delegating to super() runs the abstract body (base.py:179)."""

        class DelegatingStrategy(Strategy):
            def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
                return super().generate_signals(data)  # type: ignore[safe-super]

        strategy = DelegatingStrategy(name="Delegating")
        assert strategy.generate_signals({}) is None


def _ohlcv_frame() -> pd.DataFrame:
    dates = pd.date_range("2023-01-01", periods=80, freq="D")
    df: pd.DataFrame = pd.DataFrame(
        {
            "open": [100.0 + i * 0.5 for i in range(len(dates))],
            "high": [101.0 + i * 0.5 for i in range(len(dates))],
            "low": [99.0 + i * 0.5 for i in range(len(dates))],
            "close": [100.5 + i * 0.5 for i in range(len(dates))],
            "volume": [1000.0] * len(dates),
        },
        index=dates,
    )
    return df


def _frame_with_duplicate(position: str) -> pd.DataFrame:
    frame = _ohlcv_frame()
    dup_row = frame.iloc[[39]]
    if position == "start":
        return pd.concat([dup_row, frame])
    if position == "middle":
        result: pd.DataFrame = pd.concat([frame.iloc[:40], dup_row, frame.iloc[40:]])
        return result
    return pd.concat([frame, dup_row])


class TestDuplicateTimestampTolerance:
    """Every registered strategy must tolerate duplicate timestamp rows without crashing.

    Regression guard for the duplicate-index crash fixed in SuperTrendStrategy
    (quant_trading/strategies/examples.py); a future strategy or a revert must
    not silently reintroduce a crash on duplicated index labels.
    """

    @pytest.mark.parametrize("position", ["start", "middle", "end"])
    @pytest.mark.parametrize("key", list_strategies())
    def test_strategy_tolerates_duplicate_timestamps(self, key: str, position: str) -> None:
        strategy = create_strategy(key, name=key)
        data = {"SYM": _frame_with_duplicate(position)}
        try:
            signals = strategy.generate_signals(data)
        except ValueError:
            return  # insufficient data for the strategy's lookback is acceptable
        except Exception as exc:  # noqa: BLE001
            pytest.fail(
                f"{key} raised {type(exc).__name__} on duplicate {position} " f"timestamps: {exc}"
            )
        assert isinstance(signals, list)


def _signal_frame(seed: int, periods: int = 240) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 100.0 + np.cumsum(rng.normal(0.0, 1.5, periods))
    open_ = np.r_[close[0], close[:-1]] * (1.0 + rng.normal(0.0, 0.002, periods))
    high = np.maximum(open_, close) + rng.uniform(0.0, 1.5, periods)
    low = np.minimum(open_, close) - rng.uniform(0.0, 1.5, periods)
    dates = pd.date_range("2023-01-01", periods=periods, freq="D")
    df: pd.DataFrame = pd.DataFrame(
        {
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": rng.integers(1000, 5000, periods).astype(float),
        },
        index=dates,
    )
    return df


def _frame_with_identical_duplicate(frame: pd.DataFrame, position: str) -> pd.DataFrame:
    if position == "start":
        return pd.concat([frame.iloc[[0]], frame])
    if position == "middle":
        split = len(frame) // 2
        result: pd.DataFrame = pd.concat(
            [frame.iloc[:split], frame.iloc[[split]], frame.iloc[split:]]
        )
        return result
    return pd.concat([frame, frame.iloc[[-1]]])


class TestDuplicateTimestampInvariance:
    """Duplicate timestamps must not change any registered strategy's signals."""

    @pytest.mark.parametrize("position", ["start", "middle", "end"])
    @pytest.mark.parametrize("seed", [1, 2, 3])
    def test_signals_match_deduplicated_input(self, seed: int, position: str) -> None:
        frame = _signal_frame(seed)
        duplicated = _frame_with_identical_duplicate(frame, position)
        for key in list_strategies():
            strategy = create_strategy(key, name=key)
            try:
                expected = strategy.generate_signals({"SYM": frame})
            except ValueError:
                continue
            actual = strategy.generate_signals({"SYM": duplicated})
            assert actual == expected, (
                f"{key} signals changed with duplicate {position} timestamps " f"(seed={seed})"
            )
