"""Tests for StochRSIStrategy."""

import pandas as pd
import pytest

from quant_trading.strategies.examples import StochRSIStrategy


def create_stochrsi_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic close data for StochRSI tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return pd.DataFrame({"close": closes}, index=dates)  # type: ignore[no-any-return]


class TestStochRSIStrategy:
    """Tests for StochRSIStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = StochRSIStrategy(
            rsi_period=10,
            stoch_period=20,
            k_period=5,
            d_period=5,
            oversold=15,
            overbought=85,
            name="Test_StochRSI",
        )
        assert strategy.name == "Test_StochRSI"
        assert strategy.rsi_period == 10
        assert strategy.stoch_period == 20
        assert strategy.k_period == 5
        assert strategy.d_period == 5
        assert strategy.oversold == 15
        assert strategy.overbought == 85
        assert strategy.parameters == {
            "rsi_period": 10,
            "stoch_period": 20,
            "k_period": 5,
            "d_period": 5,
            "oversold": 15,
            "overbought": 85,
            "use_midline": False,
        }

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = StochRSIStrategy()
        assert strategy.rsi_period == 14
        assert strategy.stoch_period == 14
        assert strategy.k_period == 3
        assert strategy.d_period == 3
        assert strategy.oversold == 20
        assert strategy.overbought == 80
        assert strategy.use_midline is False
        assert strategy.name == "StochRSI"
        assert strategy.parameters == {
            "rsi_period": 14,
            "stoch_period": 14,
            "k_period": 3,
            "d_period": 3,
            "oversold": 20,
            "overbought": 80,
            "use_midline": False,
        }

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects invalid ranges and ordering."""
        with pytest.raises(ValueError, match="invalid rsi_period: the value must be positive"):
            StochRSIStrategy(rsi_period=0)
        with pytest.raises(ValueError, match="invalid rsi_period: the value must be positive"):
            StochRSIStrategy(rsi_period=-3)
        with pytest.raises(ValueError, match="invalid stoch_period: the value must be positive"):
            StochRSIStrategy(stoch_period=0)
        with pytest.raises(ValueError, match="invalid k_period: the value must be positive"):
            StochRSIStrategy(k_period=0)
        with pytest.raises(ValueError, match="invalid d_period: the value must be positive"):
            StochRSIStrategy(d_period=0)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            StochRSIStrategy(oversold=0)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            StochRSIStrategy(oversold=100)
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            StochRSIStrategy(overbought=0)
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            StochRSIStrategy(overbought=100)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be less than overbought"
        ):
            StochRSIStrategy(oversold=50, overbought=40)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be less than overbought"
        ):
            StochRSIStrategy(oversold=60, overbought=60)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "14", None, float("nan"), float("inf"), float("-inf")):
            with pytest.raises(ValueError):
                StochRSIStrategy(rsi_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                StochRSIStrategy(stoch_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                StochRSIStrategy(k_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                StochRSIStrategy(d_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                StochRSIStrategy(oversold=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                StochRSIStrategy(overbought=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid parameter values are accepted."""
        strategy = StochRSIStrategy(rsi_period=1, stoch_period=1, k_period=1, d_period=1)
        assert strategy.rsi_period == 1
        strategy = StochRSIStrategy(oversold=1.0, overbought=99.0)
        assert strategy.oversold == 1.0
        assert strategy.overbought == 99.0
        strategy = StochRSIStrategy(oversold=0.5, overbought=99.5, use_midline=True)
        assert strategy.use_midline is True

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than min_required."""
        strategy = StochRSIStrategy()
        # min_required = 14 + 14 + 3 + 3 + 5 = 39 bars.
        data = {"AAPL": create_stochrsi_data("AAPL", [100.0 + i * 0.1 for i in range(30)])}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects an oversold %K/%D crossover (buy)."""
        strategy = StochRSIStrategy()
        closes = [
            99.9849311163296,
            100.52339104280566,
            100.44716305815345,
            98.80017685224831,
            98.98436041877035,
            98.41448640580236,
            98.4457949358762,
            98.05914636042223,
            97.9708394321048,
            98.07782471484695,
            97.8190576997328,
            97.33413984034193,
            96.99523358061876,
            96.78533522638452,
            96.53831223520913,
            96.4429631279204,
            95.99629821408378,
            95.91851057847353,
            95.04148481400124,
            95.51904110100205,
            95.59930795426163,
            94.80821029332472,
            94.00560053456503,
            94.71230872662946,
            93.8808971040516,
            92.71046723748552,
            93.41941567804729,
            93.45462191294574,
            93.1279763341814,
            93.17453037863349,
            92.71007181263309,
            92.2883350556051,
            91.3112594673422,
            91.35961346019779,
            91.55741284927338,
            91.4797930114942,
            90.63973744654861,
            90.53352253354197,
            90.65813632131196,
            89.58418866116759,
            89.32145864591915,
            89.66581905816643,
        ]
        data = {"AAPL": create_stochrsi_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(89.66581905816643)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.685748741806516)
        assert signal.metadata["signal_type"] == "oversold_crossover"
        assert signal.metadata["k_percent"] == pytest.approx(16.28502516386968)
        assert signal.metadata["d_percent"] == pytest.approx(12.002733395865208)

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects an overbought %K/%D crossover (sell)."""
        strategy = StochRSIStrategy()
        closes = [
            99.34193149153012,
            99.10393374115853,
            101.30891004865407,
            101.04082081371298,
            100.98013271211529,
            100.64168661035679,
            101.05358307564501,
            102.22456866644623,
            101.02413791114289,
            102.13648408868603,
            102.80399752977785,
            102.80013089884882,
            103.26417747860442,
            103.20406273367216,
            104.33770805454702,
            103.39020140500381,
            103.52322054089058,
            104.34608632100846,
            105.00035322542415,
            104.7304378412826,
            105.36715171279359,
            105.06420695295124,
            105.08515394012046,
            106.23997220613712,
            106.54904956112522,
            106.78659512864532,
            106.34661160771621,
            106.34567746262154,
            106.59071947345784,
            107.17137768180606,
            107.70385322687468,
            107.92821010378528,
            107.49795800063153,
            108.31831048739598,
            108.50620558455081,
            108.7815447099643,
            108.99170595984765,
            109.1793279157927,
            109.70764629730405,
            109.79440084635046,
            110.07889378568866,
            110.00823546372929,
        ]
        data = {"AAPL": create_stochrsi_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(110.00823546372929)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(1.0)
        assert signal.metadata["signal_type"] == "overbought_crossover"
        assert signal.metadata["k_percent"] == pytest.approx(95.94132598311087)
        assert signal.metadata["d_percent"] == pytest.approx(98.64710866103695)

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no crossover occurs."""
        strategy = StochRSIStrategy()
        # Steady uptrend keeps %K above %D in overbought territory with no cross.
        closes = [100.0 + i * 0.2 for i in range(42)]
        data = {"AAPL": create_stochrsi_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = StochRSIStrategy()
        data = {"AAPL": create_stochrsi_data("AAPL", [100.0] * 42)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = StochRSIStrategy()
        closes_buy = [
            99.9849311163296,
            100.52339104280566,
            100.44716305815345,
            98.80017685224831,
            98.98436041877035,
            98.41448640580236,
            98.4457949358762,
            98.05914636042223,
            97.9708394321048,
            98.07782471484695,
            97.8190576997328,
            97.33413984034193,
            96.99523358061876,
            96.78533522638452,
            96.53831223520913,
            96.4429631279204,
            95.99629821408378,
            95.91851057847353,
            95.04148481400124,
            95.51904110100205,
            95.59930795426163,
            94.80821029332472,
            94.00560053456503,
            94.71230872662946,
            93.8808971040516,
            92.71046723748552,
            93.41941567804729,
            93.45462191294574,
            93.1279763341814,
            93.17453037863349,
            92.71007181263309,
            92.2883350556051,
            91.3112594673422,
            91.35961346019779,
            91.55741284927338,
            91.4797930114942,
            90.63973744654861,
            90.53352253354197,
            90.65813632131196,
            89.58418866116759,
            89.32145864591915,
            89.66581905816643,
        ]
        closes_sell = [
            99.34193149153012,
            99.10393374115853,
            101.30891004865407,
            101.04082081371298,
            100.98013271211529,
            100.64168661035679,
            101.05358307564501,
            102.22456866644623,
            101.02413791114289,
            102.13648408868603,
            102.80399752977785,
            102.80013089884882,
            103.26417747860442,
            103.20406273367216,
            104.33770805454702,
            103.39020140500381,
            103.52322054089058,
            104.34608632100846,
            105.00035322542415,
            104.7304378412826,
            105.36715171279359,
            105.06420695295124,
            105.08515394012046,
            106.23997220613712,
            106.54904956112522,
            106.78659512864532,
            106.34661160771621,
            106.34567746262154,
            106.59071947345784,
            107.17137768180606,
            107.70385322687468,
            107.92821010378528,
            107.49795800063153,
            108.31831048739598,
            108.50620558455081,
            108.7815447099643,
            108.99170595984765,
            109.1793279157927,
            109.70764629730405,
            109.79440084635046,
            110.07889378568866,
            110.00823546372929,
        ]
        data = {
            "AAPL": create_stochrsi_data("AAPL", closes_buy),
            "MSFT": create_stochrsi_data("MSFT", closes_sell),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = StochRSIStrategy()
        closes = [
            99.9849311163296,
            100.52339104280566,
            100.44716305815345,
            98.80017685224831,
            98.98436041877035,
            98.41448640580236,
            98.4457949358762,
            98.05914636042223,
            97.9708394321048,
            98.07782471484695,
            97.8190576997328,
            97.33413984034193,
            96.99523358061876,
            96.78533522638452,
            96.53831223520913,
            96.4429631279204,
            95.99629821408378,
            95.91851057847353,
            95.04148481400124,
            95.51904110100205,
            95.59930795426163,
            94.80821029332472,
            94.00560053456503,
            94.71230872662946,
            93.8808971040516,
            92.71046723748552,
            93.41941567804729,
            93.45462191294574,
            93.1279763341814,
            93.17453037863349,
            92.71007181263309,
            92.2883350556051,
            91.3112594673422,
            91.35961346019779,
            91.55741284927338,
            91.4797930114942,
            90.63973744654861,
            90.53352253354197,
            90.65813632131196,
            89.58418866116759,
            89.32145864591915,
            89.66581905816643,
            float("nan"),
        ]
        data = {"AAPL": create_stochrsi_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_interior_indicator(self) -> None:
        """Test generate_signals skips when an interior NaN propagates to %K/%D."""
        strategy = StochRSIStrategy()
        # NaN at an interior index poisons the EMA, leaving %K/%D NaN at the last bar.
        closes = [100.0 + i * 0.1 for i in range(28)] + [float("nan")] + [100.0] * 13
        data = {"AAPL": create_stochrsi_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1 when a signal is generated."""
        strategy = StochRSIStrategy()
        closes = [
            99.9849311163296,
            100.52339104280566,
            100.44716305815345,
            98.80017685224831,
            98.98436041877035,
            98.41448640580236,
            98.4457949358762,
            98.05914636042223,
            97.9708394321048,
            98.07782471484695,
            97.8190576997328,
            97.33413984034193,
            96.99523358061876,
            96.78533522638452,
            96.53831223520913,
            96.4429631279204,
            95.99629821408378,
            95.91851057847353,
            95.04148481400124,
            95.51904110100205,
            95.59930795426163,
            94.80821029332472,
            94.00560053456503,
            94.71230872662946,
            93.8808971040516,
            92.71046723748552,
            93.41941567804729,
            93.45462191294574,
            93.1279763341814,
            93.17453037863349,
            92.71007181263309,
            92.2883350556051,
            91.3112594673422,
            91.35961346019779,
            91.55741284927338,
            91.4797930114942,
            90.63973744654861,
            90.53352253354197,
            90.65813632131196,
            89.58418866116759,
            89.32145864591915,
            89.66581905816643,
        ]
        data = {"AAPL": create_stochrsi_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_default_periods(self) -> None:
        """Test generate_signals with the default (14, 14, 3, 3) periods."""
        strategy = StochRSIStrategy()
        # 45 bars is above min_required=39; steady trend -> no signal.
        closes = [100.0 + i * 0.25 for i in range(45)]
        data = {"AAPL": create_stochrsi_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the close column is missing."""
        strategy = StochRSIStrategy()
        df = pd.DataFrame(
            {"volume": [1_000_000.0] * 40},
            index=pd.date_range("2023-01-01", periods=40, freq="D"),
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_midline_cross_up(self) -> None:
        """Test generate_signals detects a midline cross up (buy) with use_midline."""
        strategy = StochRSIStrategy(use_midline=True)
        closes = [
            50.612275736415555,
            54.059109469533624,
            59.35520955729705,
            62.65906218726301,
            65.1813059320603,
            66.42431356683522,
            65.65780659305294,
            64.620901678686,
            61.684072712015904,
            59.304155932605,
            54.21597477651581,
            49.77640812815045,
            45.85033358284794,
            42.501287771987876,
            40.19590058749021,
            39.481728360434474,
            40.218958816599205,
            41.85075015436386,
            45.2858400990043,
            48.98426179327564,
            53.71753860623989,
            59.05348551864696,
            63.419329224810696,
            67.14991889119943,
            70.32283207128482,
            72.38778233947927,
            73.28155775662478,
            71.70666814894568,
            69.5252307204557,
            66.66597427208937,
            62.151864650598874,
            58.064245137720604,
            54.25750561262541,
            50.530468369958854,
            47.63697361900545,
            46.23722887465142,
            44.96255859218472,
            47.2892913255566,
            49.18271350295617,
            52.5696341439239,
            57.55712474892842,
            62.510163465604805,
        ]
        data = {"AAPL": create_stochrsi_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.price == pytest.approx(62.510163465604805)
        assert signal.strength == pytest.approx(0.3301376077759554)
        assert signal.metadata["signal_type"] == "midline_cross_up"
        assert signal.metadata["k_percent"] == pytest.approx(53.01376077759554)
        assert signal.metadata["d_percent"] == pytest.approx(35.49991065546416)

    def test_generate_signals_midline_cross_down(self) -> None:
        """Test generate_signals detects a midline cross down (sell) with use_midline."""
        strategy = StochRSIStrategy(use_midline=True)
        closes = [
            50.122960281780315,
            45.73912416597924,
            41.81456981223849,
            38.89715871939213,
            37.34053687860243,
            36.430317276608335,
            37.65964073031532,
            39.68372145978924,
            43.26031191724506,
            47.33697519090582,
            51.832879427551816,
            56.14500065090011,
            61.354851365855794,
            65.33502113404597,
            67.9364219315644,
            69.5679608614201,
            69.38413877059858,
            68.16354048907581,
            65.5187707987139,
            62.76436768885115,
            58.33725754236104,
            53.86251491135258,
            49.54464667982669,
            46.452520305246445,
            44.45510559392462,
            42.91295169397237,
            42.68161218169732,
            44.841294240922316,
            47.630254720669996,
            51.32895265965915,
            55.81884242693341,
            60.794934326566654,
            65.37023379151525,
            69.67613688015567,
            72.55647379124487,
            75.41366977499266,
            75.85834677277039,
            75.82436426202243,
            72.7167186770149,
            70.54140256371902,
            66.82024744106387,
            62.19712021671456,
        ]
        data = {"AAPL": create_stochrsi_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "sell"
        assert signal.price == pytest.approx(62.19712021671456)
        assert signal.strength == pytest.approx(0.3000046030472496)
        assert signal.metadata["signal_type"] == "midline_cross_down"
        assert signal.metadata["k_percent"] == pytest.approx(49.99953969527504)
        assert signal.metadata["d_percent"] == pytest.approx(68.84749394184402)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
