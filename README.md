# Quantitative Trading Framework

A modular Python framework for algorithmic trading strategies, backtesting, and portfolio management.

## Features

- **Strategy Framework**: Abstract base class for creating custom trading strategies
- **Built-in Strategies**: 64 registered strategies (see Strategy Registry below), including MA/EMA crossover, RSI, Stochastic RSI, Bollinger Bands/%B, Bollinger Band Width, MACD, MACD Histogram, SuperTrend, Donchian/Keltner channels, ATR channel breakout, Ichimoku, HMA, Parabolic SAR, VWAP, Anchored VWAP, VWAP Bands, VWMA crossover, VWMA envelope, Vortex, ADX, CCI, Williams %R, OBV/CMF/MFI/Force Index, Elder Ray, momentum/ROC/TRIX/DPO, Coppock Curve, volume oscillators (VROC, PVO, VPT, NVI/PVI), Aroon, PPO, Chande/Chaikin oscillators, Chaikin Volatility, Ultimate Oscillator, SMI, Fisher Transform, KST, True Strength Index, Relative Vigor Index, Accumulation/Distribution, Linear Regression Channel, KAMA, Connors RSI, and more
- **Backtesting Engine**: Event-driven backtest with realistic costs (commission, slippage), long and short positions
- **Data Providers**: Yahoo Finance and Alpha Vantage integrations with caching support, plus an offline synthetic data provider (`SyntheticDataProvider`, `create_synthetic_data`, `create_synthetic_provider`)
- **Portfolio Management**: Position tracking, rebalancing, and allocation
- **Risk Management**: Position limits, portfolio limits, stop-loss/take-profit
- **Performance Metrics**: Sharpe, Sortino, Calmar ratios, max drawdown, VaR, win rate, profit factor
- **Market Regime Detection**: Classify equity curves into bull/bear/sideways regimes (low/high volatility)
- **Monte Carlo Simulation**: Bootstrap and parametric simulation of backtest outcomes
- **Parameter Optimization**: Grid search, random search, Bayesian optimization, and walk-forward analysis
- **Parameter Sensitivity Analysis**: 1D and 2D sensitivity plots, parameter interaction heatmaps, and HTML reports for optimization results (`generate_sensitivity_report_html`, `SensitivityConfig`, `create_1d_sensitivity_plot`, `create_2d_sensitivity_heatmap`, `create_parameter_interaction_heatmap`, `prepare_sensitivity_data`)
- **Configuration**: YAML-based configuration system
- **HTML Backtest Reports**: Generate standalone HTML reports from a backtest
  result, with embedded equity/drawdown/monthly-returns/trade-distribution/
  rolling-metrics charts, a metrics table, and a trade details table
  (`generate_html_report`, `ReportConfig`)

## Installation

```bash
pip install -r requirements.txt
# Or for development:
pip install -e ".[dev]"
```

## Quick Start

```python
from datetime import datetime, timedelta
from quant_trading.backtest.engine import run_backtest
from quant_trading.data.providers import DataManager
from quant_trading.data.synthetic import create_synthetic_provider
from quant_trading.strategies.examples import MovingAverageCrossover

# Define strategy
strategy = MovingAverageCrossover(fast_period=10, slow_period=30)

# Deterministic, offline synthetic data (no network or API key required).
# Use fixed dates so the output is identical on every run.
symbols = ["AAPL", "MSFT", "GOOGL"]
end_date = datetime(2024, 1, 1)
start_date = end_date - timedelta(days=365)

provider = create_synthetic_provider(symbols, days=365, seed=42, end_date=end_date)
data_manager = DataManager([provider])

result = run_backtest(
    strategy=strategy,
    symbols=symbols,
    start=start_date,
    end=end_date,
    initial_capital=100000.0,
    data_manager=data_manager,
)

print(f"Total Return: {result.total_return_pct:.2f}%")
print(f"Trading Costs: {result.total_costs:.2f}")
print(f"Sharpe Ratio: {result.metrics.sharpe_ratio:.2f}")
print(f"Max Drawdown: {result.metrics.max_drawdown_pct:.2f}%")
print(f"Unrealized PnL: {result.metrics.unrealized_pnl:.2f}")
```

## Project Structure

```
quant_trading/
├── strategies/          # Trading strategies
│   ├── base.py         # Base classes (Strategy, Signal, Position)
│   ├── examples.py     # Built-in strategies
│   └── factory.py      # Strategy registry and factory
├── backtest/           # Backtesting engine
│   ├── engine.py       # Main backtest engine
│   ├── metrics.py      # Performance metrics
│   ├── analysis.py     # Regime and trade analysis helpers
│   ├── trade_analysis.py # Detailed trade-level analysis
│   ├── trade_log.py    # Trade log interpretation and round-trip pairing
│   └── report.py       # HTML backtest report generation
 ├── data/               # Data providers
 │   ├── providers.py    # Base interfaces
 │   ├── synthetic.py    # Deterministic synthetic data generator
  │   ├── file_provider.py  # File-based data provider (CSV/Parquet)
  │   ├── yfinance_provider.py  # Yahoo Finance and Alpha Vantage implementations
  │   ├── polygon_provider.py  # Polygon.io market data provider
  │   ├── finnhub_provider.py  # Finnhub market data provider
  │   └── tiingo_provider.py  # Tiingo market data provider
├── portfolio/          # Portfolio management
│   ├── mean_variance.py   # Mean-variance portfolio optimization
│   ├── portfolio.py    # Portfolio and holdings
│   └── rebalancer.py   # Rebalancing logic
├── risk/               # Risk management
│   ├── limits.py       # Position/portfolio limits
│   ├── manager.py      # Risk manager
│   └── metrics.py      # Risk metrics
├── optimization/       # Parameter optimization
│   ├── base.py         # Base classes and objective functions
│   ├── grid_search.py  # Exhaustive grid search
│   ├── random_search.py# Randomized search
│   ├── bayesian.py     # Bayesian optimization
│   ├── walk_forward.py # Walk-forward analysis
│   └── sensitivity.py  # Parameter sensitivity analysis
├── monte_carlo/        # Monte Carlo simulation
│   └── simulator.py    # Bootstrap and parametric simulation
├── regime/             # Market regime detection
│   └── detector.py     # Bull/bear/sideways regime classification
├── config/             # Configuration
│   └── settings.py     # Config classes
└── utils/              # Utilities
    ├── formatting.py   # Number formatting
    └── logging.py      # Logging setup
```

## Strategy Registry

Strategies can be registered in a global registry and created dynamically by
key, with optional aliases. The built-in strategies are pre-registered:

- `ma` (aliases: `moving_average`, `ma_crossover`) → `MovingAverageCrossover`
- `ma_envelope` (aliases: `moving_average_envelope`, `envelope`) → `MovingAverageEnvelopeStrategy`
- `rsi` (alias: `rsi_mean_reversion`) → `RSIStrategy`
- `bb` (aliases: `bollinger_bands`, `bollinger`) → `BollingerBandsStrategy`
- `bbpct` (aliases: `bollinger_bands_pct`, `percent_b`) → `BollingerPercentBStrategy`
- `bbw` (aliases: `bollinger_band_width`, `bb_width`) → `BollingerBandWidthStrategy`
- `macd` (alias: `macd_crossover`) → `MACDStrategy`
- `macd_hist` (alias: `macd_histogram`) → `MACDHistogramStrategy`
- `ema` (aliases: `ema_crossover`, `exponential_ma_crossover`) → `EMACrossover`
- `eom` (aliases: `ease_of_movement`) → `EaseOfMovementStrategy`
- `supertrend` (aliases: `st`, `super_trend`) → `SuperTrendStrategy`
- `donchian` (aliases: `donchian_channel`, `dc`) → `DonchianChannelStrategy`
- `aroon` (alias: `aroon_oscillator`) → `AroonStrategy`
- `keltner` (aliases: `kc`, `keltner_channel`) → `KeltnerChannelStrategy`
- `stoch` (aliases: `stochastic`, `stoch_oscillator`) → `StochasticOscillatorStrategy`
- `stochrsi` (aliases: `stochastic_rsi`, `stoch_rsi`) → `StochRSIStrategy`
- `ichimoku` (alias: `ichimoku_cloud`) → `IchimokuCloudStrategy`
- `kama` (aliases: `kaufman_adaptive_ma`, `kaufman`) → `KAMA`
- `klinger` (aliases: `klinger_oscillator`) → `KlingerOscillatorStrategy`
- `hma` (alias: `hull_moving_average`) → `HullMovingAverageStrategy`
- `sar` (aliases: `parabolic_sar`, `psar`) → `ParabolicSARStrategy`
- `vwap` → `VWAPStrategy`
- `anchored_vwap` → `AnchoredVWAPStrategy`
- `vwap_bands` (aliases: `vwap_bands_strategy`, `vwap_std_bands`) → `VWAPBandsStrategy`
- `vwma` (aliases: `volume_weighted_ma`, `vwma_crossover`) → `VolumeWeightedMovingAverageCrossover`
- `vwma_envelope` (aliases: `volume_weighted_ma_envelope`, `vwma_env`) → `VWMAEnvelopeStrategy`
- `vortex` (alias: `vortex_indicator`) → `VortexStrategy`
- `vpt` (alias: `volume_price_trend`) → `VolumePriceTrendStrategy`
- `chop` (aliases: `choppiness`, `choppiness_index`) → `ChoppinessIndexStrategy`
- `fisher` (alias: `fisher_transform`) → `FisherTransformStrategy`
- `kst` (alias: `know_sure_thing`) → `KSTStrategy`
- `lrc` (aliases: `linear_regression_channel`, `linreg_channel`) → `LinearRegressionChannelStrategy`
- `vroc` (alias: `volume_rate_of_change`) → `VolumeRateOfChangeStrategy`
- `ao` (alias: `awesome_oscillator`) → `AwesomeOscillatorStrategy`
- `vol` (alias: `volume_oscillator`) → `VolumeOscillatorStrategy`
- `ppo` (aliases: `percentage_price_oscillator`, `ppo_strategy`) → `PercentagePriceOscillatorStrategy`
- `pvo` (aliases: `percentage_volume_oscillator`, `pvo_strategy`) → `PercentageVolumeOscillatorStrategy`
- `cho` (alias: `chaikin_oscillator`) → `ChaikinOscillatorStrategy`
- `cvi` (alias: `chaikin_volatility`) → `ChaikinVolatilityStrategy`
- `cmo` (alias: `chande_momentum_oscillator`) → `ChandeMomentumOscillatorStrategy`
- `chande_kroll` (aliases: `chande_kroll_stop`, `cks`) → `ChandeKrollStopStrategy`
- `momentum` (alias: `mom`) → `MomentumStrategy`
- `adx` (alias: `average_directional_index`) → `ADXStrategy`
- `atr` (aliases: `average_true_range`, `atr_channel`) → `AverageTrueRangeStrategy`
- `cci` (alias: `commodity_channel_index`) → `CCIStrategy`
- `williamsr` (alias: `williams_pct_r`) → `WilliamsRStrategy`
- `obv` (alias: `on_balance_volume`) → `OBVStrategy`
- `nvi` (alias: `negative_volume_index`) → `NegativeVolumeIndexStrategy`
- `pvi` (alias: `positive_volume_index`) → `PositiveVolumeIndexStrategy`
- `cmf` (alias: `chaikin_money_flow`) → `ChaikinMoneyFlowStrategy`
- `force_index` (aliases: `forceindex`, `fi`) → `ForceIndexStrategy`
- `mfi` (alias: `money_flow_index`) → `MoneyFlowIndexStrategy`
- `roc` (alias: `rate_of_change`) → `RateOfChangeStrategy`
- `coppock` → `CoppockCurveStrategy`
- `trix` → `TrixStrategy`
- `ultimate_oscillator` (aliases: `uo`, `ultimate`) → `UltimateOscillatorStrategy`
- `dpo` (aliases: `detrended_price_oscillator`) → `DetrendedPriceOscillatorStrategy`
- `smi` (aliases: `stochastic_momentum_index`) → `StochasticMomentumIndexStrategy`
- `elder_ray` (aliases: `elder_ray_index`, `erp`) → `ElderRayStrategy`
- `adl` (aliases: `accumulation_distribution`, `ad_line`) → `AccumulationDistributionStrategy`
- `tsi` (aliases: `true_strength_index`, `tsi_indicator`) → `TrueStrengthIndexStrategy`
- `rvi` (aliases: `relative_vigor_index`, `rvi_indicator`) → `RelativeVigorIndexStrategy`
- `connors_rsi` (aliases: `corsi`, `crsi`) → `ConnorsRSIStrategy`
- `ker` (alias: `kaufman_efficiency_ratio`) → `KaufmanEfficiencyRatioStrategy`

```python
from quant_trading.strategies import (
    MovingAverageCrossover,
    create_strategy,
    get_strategy,
    list_strategies,
    register_strategy,
    strategy_keys,
)

# Create a built-in strategy by key or alias
strategy = create_strategy("ma", fast_period=5, slow_period=20)
assert get_strategy("ma_crossover") is MovingAverageCrossover

# Register a custom strategy (optionally with aliases)
register_strategy("my_strategy", MyStrategy, aliases=["my_algo"])
custom = create_strategy("my_strategy")

print(strategy_keys())     # primary keys + aliases
print(list_strategies())   # primary keys -> classes
```

`Strategy.from_config(config)` also resolves strategies through the registry:

```python
strategy = Strategy.from_config({
    "type": "rsi",
    "name": "MyRSI",
    "parameters": {"period": 21, "oversold": 25, "overbought": 75},
})
```

## Running Tests

```bash
# Full suite: unit tests plus the doctests embedded in quant_trading/,
# benchmarks/, and examples/ (testpaths in pyproject.toml)
pytest -v
```

## Code Quality

```bash
# Linting
ruff check .

# Type checking (quant_trading/ is the library; examples/ ships the
# ``quant-trading`` console entry point, so both are type-checked)
mypy quant_trading/ examples/

# Formatting
black quant_trading/ examples/
```

## Command Line Interface

The framework includes a CLI for running backtests with configurable data providers and strategies.

### Basic Usage

After installation (for example ``pip install -e .``), the CLI is available as
the ``quant-trading`` console command. During development you can also run it
directly with ``python examples/cli.py``.

Individual strategy parameters can be overridden on the command line. Each
strategy exposes its own period/level flags (for example ``--rsi-period`` for
RSI, ``--macd-fast``/``--macd-slow``/``--macd-signal`` for MACD, and
``--bb-period``/``--bb-std`` for Bollinger Bands); run
``quant-trading --list-strategies`` (or ``python examples/cli.py --list-strategies``)
to see the full strategy list, its defaults, and the aliases that resolve to
each strategy (for example ``dc`` for Donchian, ``st`` for SuperTrend, ``psar``
for Parabolic SAR).

```bash
# Run a backtest with default settings (MA crossover, Yahoo Finance, 1 year daily data)
quant-trading

# Run with specific strategy and symbols
quant-trading --strategy rsi --symbols AAPL MSFT --days 180

# Run with custom parameters
quant-trading --strategy bb --bb-period 20 --bb-std 2.5 --initial-capital 50000

# Print the version and exit
quant-trading --version

# Print the help message and exit
quant-trading --help

# Set the annualization period explicitly (defaults to a value derived from --interval)
quant-trading --offline --interval 1wk --periods-per-year 52

# Restrict the run to an explicit date range (overrides --days)
quant-trading --offline --start 2020-01-01 --end 2020-06-01 --symbols AAPL MSFT

# Cache downloaded data in a custom directory
quant-trading --offline --cache-dir /tmp/quant_cache --symbols AAPL --days 30
```
```bash
$ quant-trading --offline --days 0 --symbols AAPL
Error: invalid --days: the value must be at least 1 (got 0)
```

When `--start` is given explicitly, `--days` is ignored and any value is
accepted:

```bash
$ quant-trading --offline --start 2024-01-01 --days 0 --symbols AAPL
# Runs normally using the explicit start date
```

```bash
# Override strategy parameters and run a Monte Carlo simulation
quant-trading --offline --strategy macd --macd-fast 12 --macd-slow 26 --macd-signal 9 --monte-carlo --mc-method bootstrap --mc-confidence 0.95 --mc-seed 42

# Override the RSI period (default: 14)
quant-trading --offline --strategy rsi --rsi-period 14 --symbols AAPL --days 90

# Override the RSI overbought threshold (default: 70)
quant-trading --offline --strategy rsi --rsi-overbought 75 --symbols AAPL --days 90

# Tune the Stochastic Oscillator %K and %D periods
quant-trading --offline --strategy stoch --stoch-k-period 14 --stoch-d-period 3 --symbols MSFT --days 90

# Override the fast/slow periods of the default MA crossover strategy
quant-trading --offline --fast-period 5 --slow-period 20 --symbols AAPL --days 90

# Override the RSI oversold threshold (default: 30)
quant-trading --offline --strategy rsi --rsi-period 14 --rsi-oversold 25 --symbols AAPL --days 90

# Use the MACD zero line for crossovers
quant-trading --offline --strategy macd --macd-fast 12 --macd-slow 26 --macd-signal 9 --macd-zero-line --symbols AAPL --days 90

# Override the SuperTrend period and multiplier
quant-trading --offline --strategy supertrend --st-period 10 --st-multiplier 3.0 --symbols AAPL --days 90

# Override the Stochastic oversold/overbought levels
quant-trading --offline --strategy stoch --stoch-k-period 14 --stoch-d-period 3 --stoch-oversold 20 --stoch-overbought 80 --symbols AAPL --days 90

# Override the ATR period and multiplier
quant-trading --offline --strategy atr --atr-period 14 --atr-multiplier 2.0 --symbols AAPL --days 90

# Override the ADX period and trend threshold
quant-trading --offline --strategy adx --adx-period 14 --adx-threshold 25.0 --symbols AAPL --days 90

# Override the Aroon period
quant-trading --offline --strategy aroon --aroon-period 25 --symbols AAPL --days 90

# Override the Donchian channel periods
quant-trading --offline --strategy donchian --dc-period 20 --dc-exit-period 10 --symbols AAPL --days 90

# Override the Keltner Channel parameters
quant-trading --offline --strategy keltner --kc-ema-period 20 --kc-atr-period 10 --kc-multiplier 2.0 --symbols AAPL --days 90

# Use the Keltner middle cross
quant-trading --offline --strategy keltner --kc-use-middle-cross --symbols AAPL --days 90

# Override the Parabolic SAR step and max step
quant-trading --offline --strategy sar --sar-step 0.02 --sar-max-step 0.2 --symbols AAPL --days 90

# Override the Ichimoku periods
quant-trading --offline --strategy ichimoku --tenkan-period 9 --kijun-period 26 --senkou-b-period 52 --symbols AAPL --days 90

# Use the Stochastic midline filter
quant-trading --offline --strategy stoch --stoch-use-midline --symbols AAPL --days 90
```

### Data Providers

```bash
# Use Yahoo Finance (default, requires network)
quant-trading --provider yfinance

# Use Alpha Vantage (supports daily, weekly, monthly, intraday, and real-time)
quant-trading --provider alphavantage --interval 5m --days 30

# Use Alpha Vantage with weekly data
quant-trading --provider alphavantage --interval weekly --days 365

# Use Alpha Vantage with monthly adjusted data (includes dividends/splits)
quant-trading --provider alphavantage --interval monthly_adjusted --days 1095

# Use Alpha Vantage with real-time quote
quant-trading --provider alphavantage --interval quote

# Use Alpha Vantage with market status
quant-trading --provider alphavantage --interval market_status

# Use Alpha Vantage with FX daily data
quant-trading --provider alphavantage --interval fx_daily --symbols USD/EUR GBP/USD

# Use Alpha Vantage with FX intraday data
quant-trading --provider alphavantage --interval fx_5m --symbols USD/EUR

# Use Alpha Vantage with crypto data
quant-trading --provider alphavantage --interval crypto_daily --symbols BTC ETH

# Use Alpha Vantage with technical indicators (SMA is the default daily series)
quant-trading --provider alphavantage --interval sma --symbols AAPL MSFT
quant-trading --provider alphavantage --interval rsi --symbols AAPL
quant-trading --provider alphavantage --interval macd --symbols AAPL

# Use Alpha Vantage sector performance
quant-trading --provider alphavantage --interval sector

# Use Alpha Vantage with your own API key
quant-trading --provider alphavantage --alphavantage-key YOUR_API_KEY --interval 1h

# Run offline with synthetic data (deterministic, no network required)
quant-trading --offline
# or
quant-trading --provider synthetic

# Control the synthetic data span and seed with ``--synthetic-days`` and
# ``--synthetic-seed``
quant-trading --offline --synthetic-days 120 --synthetic-seed 7 --symbols AAPL --days 30
```

The `--synthetic-days` argument is checked before the run starts and must be at
least 1. A value of 0 generates a single-row (or empty) series and silently
yields an all-zero backtest, while a negative value crashes inside the data
generator:

```bash
$ quant-trading --offline --synthetic-days 0 --symbols AAPL
Error: invalid --synthetic-days: the value must be at least 1 (got 0)
```

The `--synthetic-seed` argument is checked before the run starts and must be in
the range ``[0, 2**32 - 1]`` (i.e. 0 to 4294967295). A negative seed or a seed
above ``2**32 - 1`` crashes late inside ``np.random.seed`` with a traceback:

```bash
$ quant-trading --offline --synthetic-seed -1 --symbols AAPL
Error: invalid --synthetic-seed: the value must be between 0 and 4294967295 (got -1)
```

### File data formats

The file-backed data provider reads CSV and Parquet inputs. Parquet support is
optional and requires an engine:

```bash
pip install "quant-trading[parquet]"
```

`pyarrow` is the recommended engine; `fastparquet` is also accepted. If neither
is installed, reading a `.parquet` file raises a clear `ImportError` pointing at
the extra instead of failing silently.

### Utility Commands

```bash
# List available strategies with their default parameters
quant-trading --list-strategies

# List available data providers
quant-trading --list-providers

# List available optimization objectives
quant-trading --list-objectives

# Inspect a strategy's configurable parameters (primary key or alias)
quant-trading --list-strategy-params ma
quant-trading --list-strategy-params ma_crossover
quant-trading --list-strategy-params rsi_mean_reversion

# Generate a default config.yaml file
quant-trading --init-config config.yaml

# Validate a config YAML file
quant-trading --validate-config config.yaml
```

### Combined Mode

Run all strategies together and compare results:

```bash
quant-trading --combined --symbols AAPL MSFT GOOGL --days 365
```

The analysis flags work in combined mode as well. Combined mode runs one
backtest per strategy, so there is no combined equity curve to analyse, and
the analysis is reported for the best strategy of the comparison:

```bash
quant-trading --combined --offline --regime --symbols AAPL --days 120
```

The JSON output of a combined run carries the analysis under the same keys as
a single run, next to the `best_strategy` it belongs to.

### CLI Configuration

Load settings from a YAML config file:

```bash
quant-trading --config config.yaml
```

Every section of the file configures the run: the `data` section picks the
provider, the cache directory, the bar interval and the history span, the
`backtest` section the starting capital, the costs and the annualization
period, the `risk` section the risk limits, and the `portfolio` section the
limit on the number of open positions.

A flag that is given on the command line wins over the file, so
`--initial-capital 50000` overrides the `initial_capital` of the
configuration. The flags that have no value of their own (`--initial-capital`,
`--commission`, `--slippage` and `--risk-free-rate`) default to the value of
the configuration file, or to the built-in default when no file is given.

For example, the per-trade costs and the risk-free rate can be overridden on
the command line without touching the config file:

```bash
quant-trading --offline --commission 0.001 --slippage 0.0005 --risk-free-rate 0.02 --symbols AAPL --days 30
```

The `--commission` and `--slippage` arguments are checked before the run
starts and must be in the range ``[0, 1]`` (fractions of trade value). A value
outside that range is rejected late by the library when the backtest runs:

```bash
$ quant-trading --offline --commission 1.5 --symbols AAPL
Error: invalid --commission: the value must be in the range [0, 1] (got 1.5)
```

`--risk-free-rate` is checked the same way and must be finite. A `nan` or
`inf` rate is consumed directly by the Sharpe and Sortino calculations, which
would otherwise turn every risk-adjusted metric into `nan` while the run still
exits 0:

```bash
$ quant-trading --offline --risk-free-rate nan --symbols AAPL
Error: invalid --risk-free-rate: the value must be finite (got nan)
```

`--initial-capital` is also checked for finiteness, in addition to being
positive. A `nan` or `inf` capital is not caught by a ``<= 0`` check (``nan <= 0``
and ``inf <= 0`` are both ``False``) and would otherwise make the initial value,
the final value and the return ``nan`` while the run still exits 0:

```bash
$ quant-trading --offline --initial-capital nan --symbols AAPL
Error: invalid --initial-capital: the value must be greater than 0 and finite (got nan)
```

The same check is applied by `BacktestConfig` and by the optimizers
(`BaseOptimizer`, `WalkForwardOptimizer`), so a non-finite `initial_capital` or
`periods_per_year` is rejected at construction time for library users too.

`--interval` works the same way: it overrides the `data.default_interval` of
the file, and defaults to the configured value, or to `"1d"` when no file is
given.

The `periods_per_year` of the configuration is replaced by the value that
matches the interval of the run, so the metrics are annualized for the data
that was fetched.

### Strategy Configuration

Instead of picking a built-in strategy with `--strategy` and overriding its
parameters one flag at a time, a strategy can be described in a YAML file and
passed with `--strategy-config`:

```yaml
type: rsi
name: MyRSI
parameters:
  period: 21
  oversold: 25
  overbought: 75
```

```bash
quant-trading --offline --strategy-config strat.yaml --symbols AAPL --days 120
```

The `type` is resolved through the strategy registry (a primary key or an
alias), `name` is the label the run reports, and `parameters` is forwarded to
the strategy constructor. A `--strategy-config` file overrides `--strategy` and
every individual `--*-period` / `--*-multiplier` flag that would have set the
same parameter.

The optimizer that searches the parameter space is selected with `--optimizer`,
which accepts `grid` (default), `random`, and `bayesian`:

```bash
quant-trading --offline --optimize --strategy ma \
    --optimizer bayesian \
    --ma-fast-range 5,15,5 --ma-slow-range 20,30,10 \
    --symbols AAPL --days 120
```

Every strategy parameter that can be overridden with a `--*-period`,
`--*-multiplier`, `--*-std`, or similar single-value flag can also be searched
with a matching `--*-range min,max,step` flag (for example `--rsi-period-range`,
`--macd-fast-range`, `--bb-std-range`). A range is `min,max,step` and the step
must be greater than zero; the grid optimizer evaluates the cartesian product of
all ranges given on the command line:

```bash
quant-trading --offline --optimize --strategy rsi \
    --rsi-period-range 10,18,4 \
    --symbols AAPL --days 120

quant-trading --offline --optimize --strategy macd \
    --macd-fast-range 8,12,4 --macd-slow-range 16,24,8 \
    --symbols MSFT --days 120
```

Every remaining strategy parameter has a matching `--*-range min,max,step` flag as
well (step must be > 0; the grid evaluates the cartesian product of all ranges
given). Each is shown below as a single-line command so it is executed by the
README command test suite; ranges are kept tiny (2-3 values) so each runs in
about a second:

```bash
quant-trading --offline --optimize --strategy aroon --aroon-period-range 10,20,5 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy atr --atr-period-range 5,15,2 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy atr --atr-multiplier-range 1.0,2.0,0.5 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy bb --bb-period-range 10,20,5 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy bb --bb-std-range 1.5,2.5,0.5 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy dc --dc-period-range 10,20,5 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy dc --dc-exit-period-range 5,10,2 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy ichimoku --ichimoku-tenkan-period-range 5,10,2 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy ichimoku --ichimoku-kijun-period-range 10,20,5 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy ichimoku --ichimoku-senkou-b-period-range 20,40,10 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy kc --kc-ema-period-range 10,20,5 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy kc --kc-atr-period-range 5,15,2 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy kc --kc-multiplier-range 1.0,2.0,0.5 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy macd --macd-signal-range 5,9,2 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy rsi --rsi-oversold-range 20,30,5 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy rsi --rsi-overbought-range 70,80,5 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy sar --sar-step-range 0.01,0.03,0.01 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy sar --sar-max-step-range 0.10,0.15,0.05 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy st --st-period-range 7,15,2 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy st --st-multiplier-range 2.0,3.0,0.5 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy stoch --stoch-k-period-range 10,20,5 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy stoch --stoch-d-period-range 2,5,1 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy stoch --stoch-oversold-range 10,20,5 --symbols AAPL --days 120
quant-trading --offline --optimize --strategy stoch --stoch-overbought-range 70,80,5 --symbols AAPL --days 120
```

The `random` and `bayesian` optimizers evaluate a fixed number of parameter
combinations, set with `--n-iter` (default 50). The number of parallel jobs is
controlled with `--n-jobs` (default 4). The Bayesian optimizer additionally
accepts `--bayesian-n-initial` (initial random points, default 10),
`--bayesian-acq-func` (acquisition function: `EI`, `PI`, `LCB`, `gp_hedge`;
default `EI`), `--bayesian-acq-optimizer` (`auto`, `sampling`, `lbfgs`;
default `auto`), and `--bayesian-noise` (observation noise added to the GP
kernel, default `1e-6`):

```bash
quant-trading --offline --optimize --strategy ma \
    --optimizer random --n-iter 200 --n-jobs 4 \
    --ma-fast-range 5,15,5 --ma-slow-range 20,30,10 \
    --symbols AAPL --days 120
```

The Bayesian optimizer additionally accepts `--bayesian-n-initial` (initial
random points, default 10), `--bayesian-acq-func` (acquisition function:
`EI`, `PI`, `LCB`, `gp_hedge`; default `EI`), `--bayesian-acq-optimizer`
(`auto`, `sampling`, `lbfgs`; default `auto`), and `--bayesian-noise`
(observation noise added to the GP kernel, default `1e-6`):

```bash
quant-trading --offline --optimize --strategy ma \
    --optimizer bayesian --bayesian-n-initial 3 --bayesian-acq-func PI \
    --bayesian-acq-optimizer lbfgs --bayesian-noise 1e-4 \
    --ma-fast-range 5,15,5 --ma-slow-range 20,30,10 \
    --symbols AAPL --days 60
```

The objective that the optimizer maximizes (or minimizes, for drawdown) is
selected with `--objective`, which accepts `sharpe` (default), `sortino`,
`return`, `calmar`, `drawdown`, `profit_factor`, and `win_rate`:

```bash
quant-trading --offline --optimize --strategy ma \
    --objective sortino \
    --ma-fast-range 5,15,5 --ma-slow-range 20,30,10 \
    --symbols AAPL --days 120
```

The reverse direction is available with `--output-strategy-config`, which writes
the configuration of the strategy that was run (the best result of an
optimization, the most recent walk-forward window, or the single strategy of a
regular backtest) to a YAML file, so it can be re-run later with
`--strategy-config`:

```bash
quant-trading --offline --optimize --strategy ma \
    --ma-fast-range 5,15,5 --ma-slow-range 20,30,10 \
    --symbols AAPL --days 120 \
    --output-strategy-config best_ma.yaml
quant-trading --offline --strategy-config best_ma.yaml --symbols AAPL --days 120
```

### Walk-Forward Optimization

Instead of optimizing once over the whole history, walk-forward optimization
re-optimizes inside sliding windows and measures out-of-sample parameter
stability. It is enabled with `--walk-forward`, which accepts the same
`--optimizer` and `--objective` flags as the single optimization:

```bash
quant-trading --offline --walk-forward --strategy ma \
    --wf-windows 5 --wf-train-size 0.7 \
    --ma-fast-range 5,15,5 --ma-slow-range 20,30,10 \
    --symbols AAPL --days 365
```

`--wf-anchored` (expanding windows, the default) and `--wf-rolling`
(sliding windows) select the window shape, and `--wf-optimizer` picks the
optimizer used inside each window:

```bash
quant-trading --offline --walk-forward --wf-anchored \
    --wf-windows 3 --wf-train-size 0.7 \
    --ma-fast-range 5,15,5 --ma-slow-range 20,30,10 \
    --symbols AAPL --days 120
quant-trading --offline --walk-forward --wf-rolling \
    --wf-windows 3 --wf-train-size 0.7 \
    --ma-fast-range 5,15,5 --ma-slow-range 20,30,10 \
    --symbols AAPL --days 120
quant-trading --offline --walk-forward \
    --wf-windows 3 --wf-train-size 0.7 --wf-optimizer random \
    --ma-fast-range 5,15,5 --ma-slow-range 20,30,10 \
    --symbols AAPL --days 120
quant-trading --offline --walk-forward --wf-optimizer bayesian \
    --bayesian-n-initial 2 --n-iter 5 \
    --ma-fast-range 5,15,5 --ma-slow-range 20,30,10 \
    --wf-windows 3 --wf-train-size 0.7 --symbols AAPL --days 90 \
    --n-jobs 1
```

The windows are controlled with `--wf-windows` (number of windows, default 5),
`--wf-train-size` (training fraction, default 0.7), and either `--wf-anchored`
(expanding windows, the default) or `--wf-rolling` (sliding windows). The
optimizer used inside each window is selected with `--wf-optimizer`
(`grid`, `random`, or `bayesian`; default `grid`).

The step between consecutive windows is controlled with `--wf-step-size`
(default `1.0`), given as a fraction of a window's span. The windows tile the
requested period exactly and every sub-interval is used once. A smaller step
overlaps the training spans of consecutive windows, which re-optimizes more
often over the same data:

```bash
quant-trading --offline --walk-forward \
    --wf-windows 3 --wf-train-size 0.7 --wf-step-size 0.5 \
    --ma-fast-range 5,15,5 --ma-slow-range 20,30,10 \
    --symbols AAPL --days 120
```

### Output

Save results to JSON or CSV:

```bash
quant-trading --output results.json
quant-trading --combined --output comparison.json
quant-trading --output results.csv --output-format csv
```

Generate an HTML backtest report (charts require the optional `reporting`
extra, `pip install quant-trading[reporting]`):

```bash
quant-trading --offline --symbols AAPL --days 120 --report report.html
quant-trading --offline --strategy rsi --report dark.html --report-theme dark
quant-trading --offline --report nocharts.html --report-no-charts
```

Bayesian optimization requires the optional `bayesian` extra
(`pip install quant-trading[bayesian]`); it is also included in the `dev`
extra (`pip install -e ".[dev]"`).

In `--combined` mode the report is written for the best strategy (by Sharpe
ratio). The `--report-no-charts`, `--report-no-trades`, `--report-no-monthly`,
and `--report-no-rolling` flags disable individual report sections.

### Error Reporting

A mistake in the invocation is reported as a one-line message and the exit
code `1`, not as a traceback:

```bash
$ quant-trading --strategy nosuchstrategy --offline --symbols AAPL --days 30
Error: Unknown strategy: nosuchstrategy. Available: ['ema', 'ma', 'rsi', ...]

$ quant-trading --config missing.yaml --offline --symbols AAPL --days 30
Error: could not read config file 'missing.yaml': No such file or directory

$ cat /tmp/cfg.yaml
backtest:
  initial_capital: abc
$ quant-trading --config /tmp/cfg.yaml --offline --symbols AAPL --days 30
Error: invalid config field BacktestConfig.initial_capital: expected <class 'float'>, got str ('abc')

$ cat /tmp/broken.yaml
backtest: {initial_capital: 100.0
$ quant-trading --config /tmp/broken.yaml --offline --symbols AAPL --days 30
Error: Invalid YAML in /tmp/broken.yaml: ...
```

The same holds for a missing `--strategy-config` file, a `--output` path whose
directory does not exist and a configuration file that is not valid YAML.

A config file whose *values* have the wrong type (for example a string where a
number is expected, or an integer where a boolean is expected) is reported the
same way, instead of failing deep inside the library:

A `--strategy-config` file whose *content* is wrong is reported the same way,
instead of failing inside the strategy constructor:

```bash
$ quant-trading --strategy-config broken.yaml --offline --symbols AAPL --days 30
Error: invalid strategy config 'broken.yaml': 'parameters' must be a mapping, got int
```

The `--*-range` arguments of the optimization mode are checked before the run
starts. A range is `min,max,step` and the step has to be greater than zero,
because a step of zero would make the grid search loop forever:

```bash
$ quant-trading --optimize --ma-fast-range 5,20,0 --offline --symbols AAPL --days 30
Error: invalid --ma-fast-range: Invalid range 5,20,0: the step must be greater than 0
```

The `--mc-simulations` argument of the Monte Carlo mode is checked before the
run starts. It has to be at least 1, because a count of zero produces an empty
simulation set and a confusing downstream failure:

```bash
$ quant-trading --monte-carlo --mc-simulations 0 --offline --symbols AAPL --days 30
Error: invalid --mc-simulations: the value must be at least 1 (got 0)
```

The `--wf-step-size` argument of the walk-forward mode is checked before the
run starts. It is a fraction of a window's span and has to be in the range
`(0, 1]`, because a step of zero would keep the windows from advancing and a
step above one would exceed a window's span:

```bash
$ quant-trading --offline --walk-forward --wf-step-size 0 --symbols AAPL --days 30
Error: invalid --wf-step-size: the value must be in the range (0, 1] (got 0.0)
```

The `--wf-windows` argument of the walk-forward mode is checked before the
run starts. It is the number of windows and has to be at least 1, because zero
or negative windows are degenerate and would produce no out-of-sample result:

```bash
$ quant-trading --offline --walk-forward --wf-windows 0 --symbols AAPL --days 30
Error: invalid --wf-windows: the value must be at least 1 (got 0)
```

The `--periods-per-year` argument is checked before the run starts. It is the number of
trading periods per year used for annualization and has to be at least 1, because zero or
negative values divide by zero deep inside the metrics calculation:

```bash
$ quant-trading --periods-per-year 0 --symbols AAPL --days 30
Error: invalid --periods-per-year: the value must be at least 1 (got 0)
```

The `--mc-confidence` argument of the Monte Carlo mode is checked before the
run starts. It is the confidence level for the confidence intervals and has to
be in the range `(0, 1]`, because values outside this range are not valid
probabilities:

```bash
$ quant-trading --offline --monte-carlo --mc-confidence 1.5 --symbols AAPL --days 30
Error: invalid --mc-confidence: the value must be in the range (0, 1] (got 1.5)
```

The `--mc-jobs` argument of the Monte Carlo mode is checked before the
run starts. It is the number of parallel worker processes and has to be at
least 1, or `-1` to use all CPU cores, because zero or negative values
(other than `-1`) have no meaning for joblib:

```bash
$ quant-trading --offline --monte-carlo --mc-jobs 0 --symbols AAPL --days 30
Error: invalid --mc-jobs: the value must be at least 1, or -1 for all CPU cores (got 0)
```

The `--wf-train-size` argument of the walk-forward mode is checked before
the run starts. It is the fraction of each window used for training and has
to be in the range `(0, 1]`, because a value of zero or below would leave no
training data and a value above one would exceed the window span:

```bash
$ quant-trading --offline --walk-forward --wf-train-size 0 --symbols AAPL --days 30
Error: invalid --wf-train-size: the value must be in the range (0, 1] (got 0.0)
```

```bash
$ quant-trading --offline --walk-forward --wf-train-size 1.5 --symbols AAPL --days 30
Error: invalid --wf-train-size: the value must be in the range (0, 1] (got 1.5)
```

The `--n-iter` argument of the optimization mode is checked before the run
starts. It is the number of iterations for random or Bayesian optimization and
has to be at least 1, because zero or negative iterations produce no search
steps:

```bash
$ quant-trading --offline --optimize --optimizer random --n-iter 0 --symbols AAPL --days 30
Error: invalid --n-iter: the value must be at least 1 (got 0)
```

The `--bayesian-n-initial` argument of the optimization mode is checked
before the run starts. It is the number of initial random points for Bayesian
optimization and has to be at least 1, and at most `--n-iter`, because a
value below 1 leaves no initial design and a value above `--n-iter` exceeds
the total budget:

```bash
$ quant-trading --offline --optimize --optimizer bayesian --bayesian-n-initial 0 --symbols AAPL --days 30
Error: invalid --bayesian-n-initial: the value must be at least 1 (got 0)
```

```bash
$ quant-trading --offline --optimize --optimizer bayesian --n-iter 10 --bayesian-n-initial 15 --symbols AAPL --days 30
Error: invalid --bayesian-n-initial: must be <= --n-iter (got 15 > 10)
```

The `--bayesian-noise` argument of the optimization mode is checked before
the run starts. It is the observation noise added to the Gaussian process
kernel and has to be greater than 0, because non-positive noise breaks the
GP covariance matrix:

```bash
$ quant-trading --offline --optimize --optimizer bayesian --bayesian-noise 0 --symbols AAPL --days 30
Error: invalid --bayesian-noise: the value must be greater than 0 (got 0)
```

The `--n-jobs` argument of the optimization mode is checked before the run
starts. It is the number of parallel jobs and has to be at least 1, or `-1`
to use all CPU cores, because values below 1 other than `-1` have no meaning
for joblib:

```bash
$ quant-trading --offline --optimize --n-jobs 0 --symbols AAPL --days 30
Error: invalid --n-jobs: the value must be at least 1, or -1 for all CPU cores (got 0)
```

The `--interval` argument is checked before the run starts. It must be a
recognized data interval (for example `1d`, `1wk`, `5m`, `1h`) or an
Alpha Vantage-specific interval, because an unrecognized interval cannot be
annualized and would produce incorrect metrics:

```bash
$ quant-trading --interval nosuchinterval --symbols AAPL --days 30
Error: invalid --interval: unrecognized interval 'nosuchinterval' ...
```

The `--risk-free-rate` argument is checked before the run starts. It must be
a finite number, because `nan` or `inf` would produce invalid Sharpe and
Sortino ratios:

```bash
$ quant-trading --offline --risk-free-rate nan --symbols AAPL --days 30
Error: invalid --risk-free-rate: the value must be finite (got nan)
```

The `--initial-capital` argument is checked before the run starts. It must be
greater than 0 and finite, because a non-positive or non-finite capital value
makes no sense for a backtest:

```bash
$ quant-trading --offline --initial-capital -1000 --symbols AAPL --days 30
Error: invalid --initial-capital: the value must be greater than 0 and finite (got -1000.0)
```

The `--commission` argument is checked before the run starts. It must be in
the range `[0, 1]`, because a commission outside this range is not a valid
fraction of trade value:

```bash
$ quant-trading --offline --commission 1.5 --symbols AAPL --days 30
Error: invalid --commission: the value must be in the range [0, 1] (got 1.5)
```

The `--slippage` argument is checked before the run starts. It must be in
the range `[0, 1]`, because a slippage fraction outside this range is not a
valid fraction of trade value:

```bash
$ quant-trading --offline --slippage 1.5 --symbols AAPL --days 30
Error: invalid --slippage: the value must be in the range [0, 1] (got 1.5)
```

The `--output` argument is checked before the run starts. The output
directory must exist, because the CLI will not create missing parent
directories:

```bash
$ quant-trading --offline --output nonexistent_dir/results.json --symbols AAPL --days 5
Error: invalid --output: the output directory does not exist '.../nonexistent_dir'
```

The `--days` argument is checked before the run starts when no explicit
`--start` date is given. It must be at least 1, because zero or negative
days would request an empty data window:

```bash
$ quant-trading --offline --days 0 --symbols AAPL
Error: invalid --days: the value must be at least 1 (got 0)
```

The `--synthetic-days` argument is checked before the run starts. It must be
at least 1, because zero or negative days would generate an empty synthetic
dataset:

```bash
$ quant-trading --offline --synthetic-days 0 --symbols AAPL
Error: invalid --synthetic-days: the value must be at least 1 (got 0)
```

The `--synthetic-seed` argument is checked before the run starts. It must be
between 0 and 4294967295 (2^32-1), because values outside this range are not
valid 32-bit unsigned integers for the random number generator:

```bash
$ quant-trading --offline --synthetic-seed -1 --symbols AAPL --days 30
Error: invalid --synthetic-seed: the value must be between 0 and 4294967295 (got -1)
```

### CLI Market Regime Analysis

Annotate a backtest's equity curve with market-regime labels
(bull/bear/sideways x low/high volatility):

```bash
# Run a backtest and print the regimes its equity curve traversed
quant-trading --offline --regime --symbols AAPL --days 120

# Override the auto-derived volatility/return thresholds
quant-trading --offline --regime --regime-window 30 --regime-vol-threshold 0.15 --regime-return-threshold 0.05

# Annualize the regime statistics with the frequency of the run
quant-trading --offline --regime --interval 1wk --symbols AAPL --days 120
```

The regime volatility and the regime return are annualized with the same
`periods_per_year` as the rest of the run, and the block reports the value it
used.

The `--regime-window` argument is checked before the run starts. It is the
rolling window used for the volatility and return statistics and has to be at
least 2, because a window of 1 (or 0) leaves every rolling statistic undefined
and yields a silent, degenerate `unknown` regime, while a negative window
crashes deep inside pandas:

```bash
$ quant-trading --offline --regime --regime-window 1 --symbols AAPL --days 30
Error: invalid --regime-window: the value must be at least 2 (got 1)
```

The `--regime-vol-threshold` and `--regime-return-threshold` arguments are also
checked before the run starts and must be finite. They default to `0.0`, which
means "derive the threshold from the data", so only `nan`/`inf` are rejected:

```bash
$ quant-trading --offline --regime --regime-vol-threshold nan --symbols AAPL
Error: invalid --regime-vol-threshold: the value must be finite (got nan)
```

```bash
$ quant-trading --offline --regime --regime-return-threshold nan --symbols AAPL
Error: invalid --regime-return-threshold: the value must be finite (got nan)
```

### CLI Trade Analysis

Detailed trade-level analysis including PnL statistics, holding periods, streaks, and per-symbol breakdowns:

```bash
# Run a backtest with detailed trade analysis
quant-trading --offline --trade-analysis --symbols AAPL --days 120
```

### Alpha Vantage Specifics

 Alpha Vantage provider supports:
 - **Daily data**: `1d` / `daily` intervals via TIME_SERIES_DAILY_ADJUSTED
 - **Weekly data**: `1w`, `weekly`, `week` intervals via TIME_SERIES_WEEKLY
 - **Weekly adjusted data**: `1wa`, `weekly_adjusted` intervals via TIME_SERIES_WEEKLY_ADJUSTED (includes dividends/splits)
 - **Monthly data**: `1mo`, `monthly`, `month` intervals via TIME_SERIES_MONTHLY
 - **Monthly adjusted data**: `1ma`, `monthly_adjusted` intervals via TIME_SERIES_MONTHLY_ADJUSTED (includes dividends/splits)
 - **Intraday data**: `1m`, `5m`, `15m`, `30m`, `1h` / `60m` intervals via TIME_SERIES_INTRADAY
 - **Global Quote**: `quote`, `realtime`, `rt` intervals via GLOBAL_QUOTE (real-time single symbol quotes)
 - **Market Status**: `market_status`, `marketstatus` intervals via MARKET_STATUS (global market hours/status)
 - **FX Daily**: `fx_daily`, `fx`, `forex_daily` intervals via FX_DAILY (symbols as "FROM/TO", e.g., "USD/EUR")
 - **FX Intraday**: `fx_intraday`, `fx_1m`, `fx_5m`, `fx_15m`, `fx_30m`, `fx_60m` intervals via FX_INTRADAY
 - **Currency Exchange Rate**: real-time forex rates via CURRENCY_EXCHANGE_RATE (use `get_currency_exchange_rate()`)
- **Crypto Daily**: `crypto_daily`, `digital_daily` intervals via DIGITAL_CURRENCY_DAILY (symbols like "BTC", "ETH")
  - **Crypto Weekly**: `crypto_weekly`, `digital_weekly` intervals via DIGITAL_CURRENCY_WEEKLY
  - **Crypto Monthly**: `crypto_monthly`, `digital_monthly` intervals via DIGITAL_CURRENCY_MONTHLY
  - **Crypto Intraday**: `crypto_intraday`, `digital_intraday` intervals via DIGITAL_CURRENCY_INTRADAY
  - **Technical Indicators**: `sma`, `ema`, `rsi`, `macd`, `bbands`, `stoch`, etc. via TIME_SERIES_<INDICATOR> (default daily series resolution; use the interval as the indicator name)
  - **Sector Performance**: `sector`, `sector_performance`, `sectors` intervals via SECTOR (single global result across requested symbols)
  - **Commodities**: `wti`, `brent`, `natural_gas`, `copper`, `aluminum`, `corn`, `wheat`, `cotton`, `sugar`, `coffee`, `all_commodities` intervals via dedicated commodity endpoints (e.g., WTI, BRENT, COPPER)
  - **Precious Metals**: `gold`, `silver` intervals via GOLD_SILVER_SPOT (spot) and GOLD_SILVER_HISTORY (historical daily/weekly/monthly)
  - **Economic Indicators**: `gdp`, `real_gdp`, `gdp_per_capita`, `cpi`, `inflation`, `retail_sales`, `durables`, `unemployment`, `nonfarm_payroll`, `interest_rate`, `fed_funds_rate`, `treasury_yield`, `consumer_sentiment` intervals via dedicated economic endpoints
  - **Demo key**: Works out of the box with `"demo"` key (rate limited, warning logged)
  - **API key validation**: Optional warning when using demo key (configurable via `warn_on_demo`)

 For production use, get a free API key from [Alpha Vantage](https://www.alphavantage.co/support/#api-key) and pass it via `--alphavantage-key` or config file.

### Example Scripts

See `examples/run_backtest.py` for a complete example of running backtests with multiple strategies (requires network access via yfinance).

For a deterministic, network-free demonstration, see
`examples/run_backtest_offline.py`. It runs the three built-in
strategies against seeded synthetic data and produces the same
output on every run:

```bash
python examples/run_backtest_offline.py
```

For a full analysis pass — market regime detection, Monte Carlo
simulation, and trade-level analysis — see
`examples/run_analysis.py`. It runs a single backtest against
synthetic data and prints all three analysis modules:

```bash
python examples/run_analysis.py
```

For a focused market regime analysis demonstration, see
`examples/run_regime.py`. It runs a moving-average crossover backtest
against seeded synthetic data and classifies the resulting equity curve
into market regimes (bull/bear/sideways x low/high volatility):

```bash
python examples/run_regime.py
```

For a parameter optimization and walk-forward optimization demonstration, see
`examples/run_optimization.py`. It runs a grid search over the fast/slow MA
periods of the `MovingAverageCrossover` strategy against seeded synthetic
data, maximizing the Sharpe ratio, and then re-optimizes the same grid inside
sliding walk-forward windows to measure out-of-sample parameter stability:

```bash
python examples/run_optimization.py
```

For a mean-variance portfolio optimization demonstration, see
`examples/run_mean_variance.py`. It uses the `MeanVarianceOptimizer` and the
`optimize_mean_variance` helper to find optimal portfolio weights that balance
expected return against risk (variance), across long-only, long-short,
target-return, and single-asset cases, using deterministic synthetic inputs:

```bash
python examples/run_mean_variance.py
```

For a parameter sensitivity analysis demonstration, see
`examples/run_sensitivity.py`. It runs the same grid search as the
optimization example, then feeds the resulting scores into the sensitivity
analysis module: `prepare_sensitivity_data` builds a tidy DataFrame,
`create_1d_sensitivity_plot` and `create_2d_sensitivity_heatmap` render
individual charts, and `generate_sensitivity_report_html` writes a standalone
HTML report (1D plots, 2D heatmaps, a parameter-interaction heatmap, and a
summary table) to `examples/output/sensitivity_report.html`:

```bash
python examples/run_sensitivity.py
```

For a trend-following demonstration using the Parabolic SAR indicator, see
`examples/run_parabolic_sar.py`. It runs the `ParabolicSARStrategy` against
seeded synthetic data, generating buy signals when price crosses above the
SAR (trend turns bullish) and sell signals when price crosses below the SAR
(trend turns bearish):

```bash
python examples/run_parabolic_sar.py
```

For a session-based VWAP demonstration, see `examples/run_vwap.py`. It runs
the `VWAPStrategy` against seeded synthetic data, generating buy signals
when price crosses above the VWAP and sell signals when price crosses below
the VWAP:

```bash
python examples/run_vwap.py
```

For a VWAP Bands mean-reversion demonstration, see `examples/run_vwap_bands.py`.
It runs the `VWAPBandsStrategy` against seeded synthetic data, generating buy
signals when price crosses below the lower VWAP band (oversold) and sell signals
when price crosses above the upper VWAP band (overbought):

```bash
python examples/run_vwap_bands.py
```

For an Anchored VWAP demonstration, see `examples/run_anchored_vwap.py`.
It runs the `AnchoredVWAPStrategy` against seeded synthetic data, computing the
cumulative VWAP from a fixed anchor date and generating buy signals when price
crosses above the anchored VWAP and sell signals when it crosses below:

```bash
python examples/run_anchored_vwap.py
```

For a Kaufman Efficiency Ratio demonstration, see `examples/run_ker.py`. It
runs the `KaufmanEfficiencyRatioStrategy` against seeded synthetic data,
generating buy signals when the KER crosses above the entry threshold (strong
trend) and sell signals when it crosses below the exit threshold (weak trend):

```bash
python examples/run_ker.py
```

For a volume-weighted moving average crossover demonstration, see
`examples/run_vwma.py`. It runs the
`VolumeWeightedMovingAverageCrossover` strategy against seeded synthetic data,
generating buy signals when the fast VWMA crosses above the slow VWMA and sell
signals when it crosses below the slow VWMA:

```bash
python examples/run_vwma.py
```

For an Ichimoku Cloud demonstration, see `examples/run_ichimoku.py`. It runs
the `IchimokuCloudStrategy` against seeded synthetic data, generating buy
signals when Tenkan-sen crosses above Kijun-sen with price above the cloud
and sell signals when Tenkan-sen crosses below Kijun-sen with price below
the cloud:

```bash
python examples/run_ichimoku.py
```

For a momentum trend-following demonstration using the MACD indicator, see
`examples/run_macd.py`. It runs the `MACDStrategy` against seeded synthetic
data, generating buy signals when the MACD line crosses above the signal line
(bullish crossover) and sell signals when the MACD line crosses below the
signal line (bearish crossover):

```bash
python examples/run_macd.py
```

For a MACD Histogram momentum demonstration, see `examples/run_macd_hist.py`. It
runs the `MACDHistogramStrategy` against seeded synthetic data, generating buy
signals when the MACD histogram crosses above zero (momentum turning bullish)
and sell signals when the histogram crosses below zero (momentum turning
bearish):

```bash
python examples/run_macd_hist.py
```

For a Bollinger Bands mean-reversion demonstration, see
`examples/run_bollinger_bands.py`. It runs the `BollingerBandsStrategy` against
seeded synthetic data, generating buy signals when price touches the lower band
and sell signals when price touches the upper band:

```bash
python examples/run_bollinger_bands.py
```

For a Bollinger Band Width volatility demonstration, see
`examples/run_bbw.py`. It runs the `BollingerBandWidthStrategy` against
seeded synthetic data, generating buy signals when BBW crosses below the low
threshold (a volatility squeeze) and sell signals when BBW crosses above the
high threshold (an expanded regime):

```bash
python examples/run_bbw.py
```

For a momentum oscillator demonstration using the RSI indicator, see
`examples/run_rsi.py`. It runs the `RSIStrategy` against seeded synthetic
data, generating buy signals when RSI is oversold (< 30) and sell signals
when RSI is overbought (> 70):

```bash
python examples/run_rsi.py
```

For a Connors RSI demonstration, see `examples/run_connors_rsi.py`. It runs the
`ConnorsRSIStrategy` against seeded synthetic data, generating buy signals
when Connors RSI is oversold (< 10) and sell signals when it is overbought
(> 90):

```bash
python examples/run_connors_rsi.py
```

For a trend-following demonstration using the Vortex Indicator, see
`examples/run_vortex.py`. It runs the `VortexStrategy` against seeded synthetic
data, generating buy signals when VI+ crosses above VI- and sell signals when
VI- crosses above VI+:

```bash
python examples/run_vortex.py
```

For an Ease of Movement demonstration, see `examples/run_ease_of_movement.py`.
It runs the `EaseOfMovementStrategy` against seeded synthetic data, generating
buy signals when EOM crosses above zero and sell signals when EOM crosses below
zero:

```bash
python examples/run_ease_of_movement.py
```

For a Percentage Price Oscillator demonstration, see `examples/run_ppo.py`. It
runs the `PercentagePriceOscillatorStrategy` against seeded synthetic data,
generating buy signals when PPO crosses above its signal line and sell signals
when PPO crosses below it:

```bash
python examples/run_ppo.py
```

For a Percentage Volume Oscillator demonstration, see `examples/run_pvo.py`.
It runs the `PercentageVolumeOscillatorStrategy` against seeded synthetic data,
generating buy signals when PVO crosses above its signal line and sell signals
when PVO crosses below it:

```bash
python examples/run_pvo.py
```

For a Stochastic Momentum Index demonstration, see `examples/run_smi.py`. It
runs the `StochasticMomentumIndexStrategy` against seeded synthetic data,
generating buy signals when the SMI line crosses above its signal line and sell
signals when it crosses below:

```bash
python examples/run_smi.py
```

For an Ultimate Oscillator demonstration, see `examples/run_ultimate_oscillator.py`.
It runs the `UltimateOscillatorStrategy` against seeded synthetic data,
generating buy signals when the oscillator crosses above its signal line and
sell signals when it crosses below:

```bash
python examples/run_ultimate_oscillator.py
```

For an ADX demonstration, see `examples/run_adx.py`. It runs the
`ADXStrategy` against seeded synthetic data, generating a buy signal when ADX
is above the trend threshold and the positive directional index exceeds the
negative one (bullish trend) and a sell signal when ADX is above the
threshold and the negative directional index exceeds the positive one
(bearish trend):

```bash
python examples/run_adx.py
```

For a Commodity Channel Index demonstration, see `examples/run_cci.py`. It runs
the `CCIStrategy` against seeded synthetic data, generating a buy signal when
the CCI crosses above the threshold (bullish) and a sell signal when it crosses
below the negative threshold (bearish):

```bash
python examples/run_cci.py
```

For a Williams %R demonstration, see `examples/run_williams_r.py`. It runs the
`WilliamsRStrategy` against seeded synthetic data, generating a buy signal
when Williams %R is below the oversold level and a sell signal when it is above
the overbought level:

```bash
python examples/run_williams_r.py
```

For an On-Balance Volume demonstration, see `examples/run_obv.py`. It runs the
`OBVStrategy` against seeded synthetic data, generating a buy signal when OBV
crosses above its signal line (rising buying pressure) and a sell signal when
it crosses below it (rising selling pressure):

```bash
python examples/run_obv.py
```

For an Elder Ray demonstration, see `examples/run_elder_ray.py`. It runs the
`ElderRayStrategy` against seeded synthetic data, generating a buy signal when
Bull Power crosses above zero (bulls take control) and a sell signal when Bear
Power crosses below zero (bears take control):

```bash
python examples/run_elder_ray.py
```

For a Klinger Oscillator demonstration, see `examples/run_klinger.py`. It runs the
`KlingerOscillatorStrategy` against seeded synthetic data, generating a buy signal
when the fast Klinger EMA crosses above the slow Klinger EMA and a sell signal
when it crosses below:

```bash
python examples/run_klinger.py
```

For a Hull Moving Average demonstration, see `examples/run_hull_moving_average.py`.
It runs the `HullMovingAverageStrategy` against seeded synthetic data, generating
buy signals when the close crosses above the HMA and sell signals when the close
crosses below the HMA:

```bash
python examples/run_hull_moving_average.py
```

For a Chaikin Money Flow demonstration, see `examples/run_chaikin_money_flow.py`.
It runs the `ChaikinMoneyFlowStrategy` against seeded synthetic data, generating
buy signals when CMF crosses above zero (positive money flow) and sell signals
when CMF crosses below zero (negative money flow):

```bash
python examples/run_chaikin_money_flow.py
```

For a Chaikin Oscillator demonstration, see `examples/run_chaikin_oscillator.py`.
It runs the `ChaikinOscillatorStrategy` against seeded synthetic data, generating
buy signals when CHO crosses above zero (accumulation momentum) and sell signals
when CHO crosses below zero (distribution momentum):

```bash
python examples/run_chaikin_oscillator.py
```

For a Chaikin Volatility demonstration, see `examples/run_cvi.py`.
It runs the `ChaikinVolatilityStrategy` against seeded synthetic data, generating
buy signals when CVI crosses above zero (volatility expanding) and sell signals
when CVI crosses below zero (volatility contracting):

```bash
python examples/run_cvi.py
```

For a Chande Momentum Oscillator demonstration, see `examples/run_chande_momentum_oscillator.py`.
It runs the `ChandeMomentumOscillatorStrategy` against seeded synthetic data,
generating buy signals when CMO crosses above zero (positive momentum) and sell
signals when CMO crosses below zero (negative momentum):

```bash
python examples/run_chande_momentum_oscillator.py
```


For a Chande Kroll Stop demonstration, see `examples/run_chande_kroll.py`. It runs
the `ChandeKrollStopStrategy` against seeded synthetic data, generating buy signals
when price crosses above the ATR-scaled short stop and sell signals when price
crosses below the ATR-scaled long stop:

```bash
python examples/run_chande_kroll.py
```


For a Choppiness Index demonstration, see `examples/run_choppiness_index.py`. It
runs the `ChoppinessIndexStrategy` against seeded synthetic data, generating buy
signals when CHOP crosses below the low threshold (trending environment) and sell
signals when CHOP crosses above the high threshold (choppy/consolidating
environment):

```bash
python examples/run_choppiness_index.py
```

For a Fisher Transform demonstration, see `examples/run_fisher_transform.py`.
It runs the `FisherTransformStrategy` against seeded synthetic data, generating
buy signals when the Fisher line crosses above its one-bar signal line and sell
signals when it crosses below:

```bash
python examples/run_fisher_transform.py
```

For a Coppock Curve demonstration, see `examples/run_coppock_curve.py`. It runs
the `CoppockCurveStrategy` against seeded synthetic data, generating buy signals
when the Coppock Curve crosses above zero (long-term momentum turns up) and sell
signals when it crosses below zero (long-term momentum turns down):

```bash
python examples/run_coppock_curve.py
```

For a Kaufman's Adaptive Moving Average demonstration, see
`examples/run_kama.py`. It runs the `KAMA` strategy against seeded synthetic
data, generating buy signals when price crosses above the KAMA line and sell
signals when price crosses below it:

```bash
python examples/run_kama.py
```

For a VWMA Envelope demonstration, see `examples/run_vwma_envelope.py`. It runs
the `VWMAEnvelopeStrategy` against seeded synthetic data, generating buy signals
when price crosses below the lower volume-weighted envelope (oversold) and sell
signals when price crosses above the upper envelope (overbought):

```bash
python examples/run_vwma_envelope.py
```

For a Detrended Price Oscillator demonstration, see
`examples/run_detrended_price_oscillator.py`. It runs the
`DetrendedPriceOscillatorStrategy` against seeded synthetic data, generating buy
signals when DPO crosses above zero (price above the displaced moving average)
and sell signals when DPO crosses below zero (price below the displaced moving
average):

```bash
python examples/run_detrended_price_oscillator.py
```

For a Donchian Channel demonstration, see `examples/run_donchian.py`. It runs the
`DonchianChannelStrategy` against seeded synthetic data, generating buy signals
when price breaks above the upper channel (highest high over the lookback
period) and sell signals when price breaks below the lower channel (lowest low
over the lookback period):

```bash
python examples/run_donchian.py
```

For an Exponential Moving Average Crossover demonstration, see
`examples/run_ema_crossover.py`. It runs the `EMACrossover` strategy against
seeded synthetic data, generating buy signals on bullish crosses (fast EMA
crosses above slow EMA) and sell signals on bearish crosses (fast EMA crosses
below slow EMA). EMAs weight recent prices more heavily, which makes the
strategy more responsive to recent price changes than the simple MA crossover:

```bash
python examples/run_ema_crossover.py
```

For a Force Index demonstration, see `examples/run_force_index.py`. It runs the
`ForceIndexStrategy` against seeded synthetic data, generating buy signals when
the smoothed Force Index crosses above zero (bullish pressure) and sell signals
when it crosses below zero (bearish pressure):

```bash
python examples/run_force_index.py
```

For a Money Flow Index demonstration, see `examples/run_money_flow_index.py`. It
runs the `MoneyFlowIndexStrategy` against seeded synthetic data, generating buy
signals when MFI crosses below the oversold level and sell signals when MFI
crosses above the overbought level:

```bash
python examples/run_money_flow_index.py
```

For a Negative Volume Index demonstration, see
`examples/run_negative_volume_index.py`. It runs the `NegativeVolumeIndexStrategy`
against seeded synthetic data, generating buy signals when NVI crosses above its
EMA (bullish) and sell signals when NVI crosses below its EMA (bearish):

```bash
python examples/run_negative_volume_index.py
```

For a Positive Volume Index demonstration, see
`examples/run_positive_volume_index.py`. It runs the `PositiveVolumeIndexStrategy`
against seeded synthetic data, generating buy signals when PVI crosses above its
EMA (bullish) and sell signals when PVI crosses below its EMA (bearish):

```bash
python examples/run_positive_volume_index.py
```

For a Rate of Change demonstration, see `examples/run_rate_of_change.py`. It runs
the `RateOfChangeStrategy` against seeded synthetic data, generating buy signals
when ROC crosses above zero (momentum turns positive) and sell signals when ROC
crosses below zero (momentum turns negative):

```bash
python examples/run_rate_of_change.py
```

For a Stochastic Oscillator demonstration, see `examples/run_stochastic.py`. It
runs the `StochasticOscillatorStrategy` against seeded synthetic data, generating
buy signals when %K crosses above %D in oversold territory (< 20) and sell
signals when %K crosses below %D in overbought territory (> 80):

```bash
python examples/run_stochastic.py
```

For a StochRSI demonstration, see `examples/run_stochastic_rsi.py`. It runs the
`StochRSIStrategy` against seeded synthetic data, generating buy signals when %K
crosses above %D in oversold territory (< 20) and sell signals when %K crosses
below %D in overbought territory (> 80):

```bash
python examples/run_stochastic_rsi.py
```

For a Volume Oscillator demonstration, see `examples/run_volume_oscillator.py`. It
runs the `VolumeOscillatorStrategy` against seeded synthetic data, generating buy
signals when the volume oscillator crosses above its signal line and sell signals
when it crosses below:

```bash
python examples/run_volume_oscillator.py
```

For a Volume Price Trend demonstration, see `examples/run_volume_price_trend.py`. It
runs the `VolumePriceTrendStrategy` against seeded synthetic data, generating buy
signals when VPT crosses above its signal line (bullish) and sell signals when it
crosses below (bearish):

```bash
python examples/run_volume_price_trend.py
```

For a Volume Rate of Change demonstration, see
`examples/run_volume_rate_of_change.py`. It runs the `VolumeRateOfChangeStrategy`
against seeded synthetic data, generating buy signals when VROC crosses above
zero (volume expanding) and sell signals when VROC crosses below zero (volume
contracting):

```bash
python examples/run_volume_rate_of_change.py
```

For a SuperTrend demonstration, see `examples/run_super_trend.py`. It runs the
`SuperTrendStrategy` against seeded synthetic data, generating buy signals when
price crosses above the SuperTrend line (trend turns bullish) and sell signals
when price crosses below it (trend turns bearish):

```bash
python examples/run_super_trend.py
```

For a True Strength Index demonstration, see `examples/run_true_strength_index.py`.
It runs the `TrueStrengthIndexStrategy` against seeded synthetic data, generating
buy signals when the TSI crosses above its signal line and sell signals when it
crosses below:

```bash
python examples/run_true_strength_index.py
```

For a Relative Vigor Index demonstration, see `examples/run_relative_vigor_index.py`.
It runs the `RelativeVigorIndexStrategy` against seeded synthetic data, generating
buy signals when the RVI crosses above its signal line and sell signals when it
crosses below:

```bash
python examples/run_relative_vigor_index.py
```

For a KST demonstration, see `examples/run_kst.py`. It runs the `KSTStrategy`
against seeded synthetic data, generating buy signals when the KST line crosses
above its signal line and sell signals when it crosses below:

```bash
python examples/run_kst.py
```

For a Linear Regression Channel demonstration, see
`examples/run_linear_regression_channel.py`. It runs the
`LinearRegressionChannelStrategy` against seeded synthetic data, generating buy
signals on pullbacks to the lower channel during an uptrend and sell signals on
rallies to the upper channel during a downtrend:

```bash
python examples/run_linear_regression_channel.py
```

For a TRIX demonstration, see `examples/run_trix.py`. It runs the `TrixStrategy`
against seeded synthetic data, generating buy signals when TRIX crosses above
zero (momentum turning positive) and sell signals when TRIX crosses below zero
(momentum turning negative):

```bash
python examples/run_trix.py
```

For a momentum demonstration, see `examples/run_momentum.py`. It runs the
`MomentumStrategy` against seeded synthetic data, generating buy signals when
momentum is positive and above the threshold and sell signals when momentum is
negative and below the negative threshold:

```bash
python examples/run_momentum.py
```

For an Accumulation/Distribution demonstration, see
`examples/run_accumulation_distribution.py`. It runs the
`AccumulationDistributionStrategy` against seeded synthetic data, generating buy
signals when ADL crosses above its signal line (accumulation) and sell signals
when ADL crosses below it (distribution):

```bash
python examples/run_accumulation_distribution.py
```

For an Awesome Oscillator demonstration, see
`examples/run_awesome_oscillator.py`. It runs the `AwesomeOscillatorStrategy`
against seeded synthetic data, generating buy signals when the AO crosses above
the zero line (bullish momentum) and sell signals when it crosses below it
(bearish momentum):

```bash
python examples/run_awesome_oscillator.py
```

For a Bollinger %B demonstration, see `examples/run_bollinger_percent_b.py`.
It runs the `BollingerPercentBStrategy` against seeded synthetic data, generating
buy signals when %B crosses below the oversold threshold (price at or below the
lower band) and sell signals when it crosses above the overbought threshold (price
at or above the upper band):

```bash
python examples/run_bollinger_percent_b.py
```

For an Aroon demonstration, see `examples/run_aroon.py`. It runs the
`AroonStrategy` against seeded synthetic data, generating buy signals when Aroon
Up crosses above Aroon Down and sell signals when Aroon Down crosses above Aroon
Up:

```bash
python examples/run_aroon.py
```

For a Keltner Channel demonstration, see `examples/run_keltner.py`. It runs the
`KeltnerChannelStrategy` against seeded synthetic data, generating buy signals when
price breaks above the upper channel and sell signals when price breaks below the
lower channel:

```bash
python examples/run_keltner.py
```

For an Average True Range Channel Breakout demonstration, see
`examples/run_atr.py`. It runs the `AverageTrueRangeStrategy`, which builds an ATR
channel anchored on the previous close and generates buy signals on upside
breakouts and sell signals on downside breakouts:

```bash
python examples/run_atr.py
```

For a Moving Average Crossover demonstration, see `examples/run_ma_crossover.py`.
It runs the `MovingAverageCrossover` strategy against seeded synthetic data,
generating buy signals on golden crosses (fast MA crosses above slow MA) and sell
signals on death crosses (fast MA crosses below slow MA):

```bash
python examples/run_ma_crossover.py
```

For a Moving Average Envelope demonstration, see `examples/run_ma_envelope.py`.
It runs the `MovingAverageEnvelopeStrategy` against seeded synthetic data, generating
buy signals when price crosses below the lower envelope (oversold) and sell signals
when price crosses above the upper envelope (overbought):

```bash
python examples/run_ma_envelope.py
```

For a portfolio rebalancing demonstration, see `examples/run_rebalancer.py`.
It runs a backtest against seeded synthetic data and then uses the
`Rebalancer` to bring the portfolio back to an equal-weight target
allocation, printing the planned actions, the executions they produce, and the
final deviations from the target:

```bash
python examples/run_rebalancer.py
```

For a risk attribution demonstration, see `examples/run_risk_attribution.py`.
It computes marginal VaR, component VaR, and volatility contributions for a
correlated four-asset portfolio, then derives equal-risk-contribution and
risk-budget weights and verifies Euler's theorem (component VaRs and volatility
contributions sum to the portfolio totals):

```bash
python examples/run_risk_attribution.py
```

For a Monte Carlo simulation demonstration, see `examples/run_monte_carlo.py`.
It runs a `MovingAverageCrossover` backtest against seeded synthetic data and
then runs the Monte Carlo module with both the bootstrap (non-parametric
resampling) and parametric (normal-distribution sampling) methods. It prints
the probability of profit, confidence intervals for total return, max drawdown
and Sharpe ratio, the expected shortfall, and a summary table comparing the two
methods:

```bash
python examples/run_monte_carlo.py
```

For a walk-forward optimization demonstration, see
`examples/run_walk_forward.py`. It runs walk-forward optimization on the
`MovingAverageCrossover` strategy against seeded synthetic data, optimizing the
fast/slow MA periods over a parameter grid using anchored (expanding) windows.
It prints per-window train/test results with best parameters and a summary
including average out-of-sample Sharpe, return, max drawdown, and the combined
out-of-sample equity curve:

```bash
python examples/run_walk_forward.py
```

## Data fetching

`DataProvider.fetch_many(requests)` fetches several distinct symbol/date
ranges in one call. Each request is a dict with optional `symbols`, `start`,
`end`, and `interval` keys (matching `fetch` defaults). It returns a dict
mapping a stable request key (`"symbols|start|end|interval"`) to a
`FetchResult`. `DataManager.fetch_many` wraps the same API and applies the
in-memory cache per request:

```python
from quant_trading.data.providers import DataManager

manager = DataManager([provider])
results = manager.fetch_many([
    {"symbols": ["AAPL"], "start": start1, "end": end1, "interval": "1d"},
    {"symbols": ["MSFT"], "start": start2, "end": end2, "interval": "1d"},
])
```

`DataManager.fetch_many` delegates to `DataProvider.fetch_many`, so providers can
batch requests. `YFinanceProvider` overrides `fetch_many` to group requests that
share a date range and fetch them with a single `yfinance.download(...,
group_by="ticker")` call rather than one HTTP request per symbol. Group results
are cached on disk (separate from per-symbol `fetch` cache keys) and each
request's result is keyed by its stable request key.

### DataManager

`DataManager` manages multiple data providers and provides in-memory caching:

```python
from quant_trading.data import (
    AlphaVantageProvider,
    DataManager,
    DataProvider,
    FileDataProvider,
    FileFormatConfig,
    FinnhubProvider,
    MarketData,
    PolygonProvider,
    SyntheticDataProvider,
    TiingoProvider,
    YFinanceProvider,
    create_alphavantage_provider,
    create_file_provider,
    create_finnhub_provider,
    create_polygon_provider,
    create_synthetic_data,
    create_synthetic_provider,
    create_tiingo_provider,
    create_yfinance_provider,
)

# Create manager with providers
manager = DataManager([YFinanceProvider(), AlphaVantageProvider()])

# Fetch with specific provider
result = manager.fetch(["AAPL"], provider_name="alphavantage", interval="5m")

# Fetch only the latest bar per symbol, without pulling a full history window
latest = manager.fetch_latest(["AAPL"])
assert latest.is_success
assert "AAPL" in latest.data

# Clear in-memory cache
manager.clear_cache()
```

### Alpha Vantage Provider

 The `AlphaVantageProvider` supports multiple endpoints:

 ```python
 from quant_trading.data.yfinance_provider import AlphaVantageProvider

 # Uses demo key by default (rate limited, logs warning)
 provider = AlphaVantageProvider()  # api_key defaults to "demo"

 # Or provide your own key
 provider = AlphaVantageProvider(api_key="YOUR_API_KEY")

 # Disable demo key warning
 provider = AlphaVantageProvider(api_key="demo", warn_on_demo=False)

 # Fetch daily data
 result = provider.fetch(["AAPL"], interval="1d")

 # Fetch weekly data
 result = provider.fetch(["AAPL"], interval="weekly")

 # Fetch weekly adjusted data (includes dividends/splits)
 result = provider.fetch(["AAPL"], interval="weekly_adjusted")

 # Fetch monthly data
 result = provider.fetch(["AAPL"], interval="monthly")

 # Fetch monthly adjusted data (includes dividends/splits)
 result = provider.fetch(["AAPL"], interval="monthly_adjusted")

 # Fetch intraday data (1m, 5m, 15m, 30m, 1h)
 result = provider.fetch(["AAPL"], interval="5m")

 # Fetch real-time single symbol quote
 result = provider.fetch(["AAPL"], interval="quote")

 # Fetch latest real-time quotes (batch)
 result = provider.fetch_latest(["AAPL", "MSFT"])

 # Get market status
 df = provider.get_market_status()

 # Get real-time currency exchange rate
 df = provider.get_currency_exchange_rate("USD", "EUR")

 # Fetch FX daily data (symbols as "FROM/TO")
 result = provider.fetch(["USD/EUR", "GBP/USD"], interval="fx_daily")

# Fetch FX intraday data
result = provider.fetch(["USD/EUR"], interval="fx_5m")

# Fetch crypto data
result = provider.fetch(["BTC", "ETH"], interval="crypto_daily")
result = provider.fetch(["BTC"], interval="crypto_weekly")
result = provider.fetch(["BTC"], interval="crypto_monthly")
result = provider.fetch(["BTC"], interval="crypto_intraday")

# Fetch technical indicators (indicator name as interval, default daily series)
result = provider.fetch(["AAPL"], interval="sma")
result = provider.fetch(["AAPL"], interval="rsi")

# Fetch sector performance
result = provider.fetch(["AAPL"], interval="sector")

# Fetch commodities (WTI, BRENT, Natural Gas, Copper, etc.)
result = provider.fetch(["WTI"], interval="wti")
result = provider.fetch(["BRENT"], interval="brent")
result = provider.fetch(["COPPER"], interval="copper")

# Fetch precious metals (gold/silver spot and history)
result = provider.fetch(["GOLD"], interval="gold")  # symbols "GOLD"/"XAU" or "SILVER"/"XAG"
result = provider.fetch(["SILVER"], interval="silver")
df = provider.get_gold_spot("GOLD")  # or "XAU" for gold, "SILVER"/"XAG" for silver
df = provider.get_gold_history("GOLD", interval="daily")  # also "weekly", "monthly"

# Fetch economic indicators (GDP, CPI, Unemployment, etc.)
result = provider.fetch(["GDP"], interval="gdp")
result = provider.fetch(["CPI"], interval="cpi")
df = provider.get_economic_indicator("REAL_GDP", interval="annual")
df = provider.get_economic_indicator("TREASURY_YIELD", interval="monthly", maturity="10year")

# Get a technical indicator directly as a DataFrame
df = provider.get_sma("AAPL")
df = provider.get_rsi("AAPL")
df = provider.get_technical_indicator("AAPL", indicator="SMA")

# Get commodity data directly
df = provider.get_commodity("WTI", interval="monthly")

# Get sector performance directly
df = provider.get_sector_performance()
  ```

Supported intervals:
  - Daily: `1d`, `daily`
  - Weekly: `1w`, `weekly`, `week`
  - Weekly Adjusted: `1wa`, `weekly_adjusted`
  - Monthly: `1mo`, `monthly`, `month`
  - Monthly Adjusted: `1ma`, `monthly_adjusted`
  - Intraday: `1m`, `5m`, `15m`, `30m`, `1h`, `60m`
  - Global Quote: `quote`, `realtime`, `rt`
  - Market Status: `market_status`, `marketstatus`
  - FX Daily: `fx_daily`, `fx`, `forex_daily` (symbols as "FROM/TO")
  - FX Intraday: `fx_intraday`, `fx_1m`, `fx_5m`, `fx_15m`, `fx_30m`, `fx_60m`
  - Crypto Daily: `crypto_daily`, `digital_daily`
  - Crypto Weekly: `crypto_weekly`, `digital_weekly`
  - Crypto Monthly: `crypto_monthly`, `digital_monthly`
  - Crypto Intraday: `crypto_intraday`, `digital_intraday`
  - Technical Indicators: `sma`, `ema`, `rsi`, `macd`, `bbands`, `stoch`, etc.
  - Sector Performance: `sector`, `sector_performance`, `sectors`
  - Commodities: `wti`, `brent`, `natural_gas`, `copper`, `aluminum`, `corn`, `wheat`, `cotton`, `sugar`, `coffee`, `all_commodities`
  - Precious Metals: `gold`, `silver` (spot via `get_gold_spot()`, history via `get_gold_history()`)
  - Economic Indicators: `gdp`, `real_gdp`, `gdp_per_capita`, `cpi`, `inflation`, `retail_sales`, `durables`, `unemployment`, `nonfarm_payroll`, `interest_rate`, `fed_funds_rate`, `treasury_yield`, `consumer_sentiment`
  - Real-time Batch: any other interval uses `BATCH_STOCK_PRICES`

  Additional methods:
  - `get_market_status()` - Returns DataFrame with global market hours/status
  - `get_currency_exchange_rate(from_currency, to_currency)` - Returns real-time FX rate
  - `get_technical_indicator(symbol, indicator="SMA", ...)` - Returns DataFrame for a TI (e.g. SMA, EMA, RSI, MACD, BBANDS, STOCH)
  - `get_sma(symbol)`, `get_ema(symbol)`, `get_rsi(symbol)`, `get_macd(symbol)`, `get_stoch(symbol)`, `get_bbands(symbol)` - Convenience wrappers for common indicators
  - `get_sector_performance()` - Returns DataFrame of sector performance rankings
  - `get_gold_spot(symbol)` - Returns spot price for gold ("GOLD"/"XAU") or silver ("SILVER"/"XAG")
  - `get_gold_history(symbol, interval)` - Returns historical prices for gold/silver (interval: "daily", "weekly", "monthly")
  - `get_commodity(function, interval)` - Returns commodity data (e.g. "WTI", "BRENT", "COPPER"; interval varies by commodity)
  - `get_economic_indicator(function, interval, **kwargs)` - Returns economic data (e.g. "REAL_GDP", "CPI", "UNEMPLOYMENT"; optional interval, maturity for treasury yields)
  - `search_symbols(query)` - Search for symbols by name or ticker

## Market Regime Analysis

A finished backtest can be inspected for the market regimes its equity curve
traversed. Regimes combine a direction signal (bull/bear/sideways) with a
volatility signal (low/high) derived from rolling-window statistics.

```python
from quant_trading.backtest import analyze_regimes

analysis = analyze_regimes(result, window=20)
print(analysis.current_regime)   # e.g. Regime.BULL_LOW_VOL
for seg in analysis.segments:
    print(seg.regime.value, seg.start, seg.end, seg.volatility, seg.return_pct)
```

The analysis is also available from the CLI:

```bash
quant-trading --offline --regime --symbols AAPL --days 120
```

For a deterministic, network-free demonstration of market regime analysis, see
`examples/run_regime.py`. It runs a moving-average crossover backtest against
seeded synthetic data and classifies the resulting equity curve into market
regimes:

```bash
python examples/run_regime.py
```

Optional explicit thresholds can be supplied to override the auto-derived
defaults:

```python
analysis = analyze_regimes(
    result,
    window=20,
    vol_threshold=0.15,
    return_threshold=0.05,
)
```

### Regime Annualization

The rolling volatility and the rolling mean return the detector compares
against the thresholds are annualized, so they have to be scaled with the
frequency of the data. `periods_per_year` is the number of periods that make
up a year (252 for daily bars, 52 for weekly, 12 for monthly):

```python
analysis = analyze_regimes(result, window=20, periods_per_year=52)
print(analysis.periods_per_year)   # 52
print(analysis.summary()["periods_per_year"])
```

The default is `252`, so a daily run behaves as before. The CLI derives the
value from the interval of the run in the same way it does for the backtest
metrics and the Monte Carlo simulation, so a weekly run reports a regime
volatility that is consistent with the rest of its output:

```bash
quant-trading --offline --regime --periods-per-year 52 --symbols AAPL --days 120
```

A threshold that is left at its default is derived from the series itself (the
mean of the rolling statistics), and it is derived in the same annualized
units, so the labels of the segments do not change with the period count —
only the reported volatility does. A threshold that is given explicitly is a
fixed number in annualized units, so it does *not* follow the period count:
an explicit threshold has to be re-stated for the frequency it is used with.

## Monte Carlo Simulation

Run many simulated backtests by resampling the equity curve's daily
returns (bootstrap) or drawing from a fitted normal distribution
(parametric). This produces a distribution of outcomes — Sharpe, drawdown,
total return — and estimates the probability of profit and the confidence
interval around the original result.

```python
from quant_trading.monte_carlo import run_monte_carlo

mc = run_monte_carlo(result, n_simulations=1000, method="bootstrap", random_state=42)
print(f"Probability of profit: {mc.probability_of_profit():.2%}")
lower, upper = mc.get_confidence_interval("total_return_pct")
print(f"95% CI for total return: [{lower:.2f}%, {upper:.2f}%]")
```

The analysis is also available from the CLI:

```bash
quant-trading --offline --monte-carlo --symbols AAPL --days 120
```

Override the simulation parameters:

```bash
quant-trading --offline --monte-carlo --mc-simulations 500 --mc-method parametric --mc-confidence 0.99 --mc-seed 7 --mc-jobs 4
```

The `--mc-seed` argument is checked before the run starts and must be a
non-negative integer (omit it for a nondeterministic run):

```
$ quant-trading --offline --monte-carlo --mc-seed -1 --symbols AAPL
Error: invalid --mc-seed: the value must be at least 0 (got -1)
```

The `--mc-jobs` argument controls the number of parallel worker processes
(default 1). It is checked before the run starts and must be at least 1, or
`-1` to use all CPU cores:

```
$ quant-trading --offline --monte-carlo --mc-jobs 0 --symbols AAPL
Error: invalid --mc-jobs: the value must be at least 1, or -1 for all CPU cores (got 0)
```

The simulated Sharpe and Sortino are computed with the risk-free rate of the
run, so they are consistent with the Sharpe of the backtest itself. Pass the
rate explicitly to compute them with a different one:

```python
mc = run_monte_carlo(result, risk_free_rate=0.05)
```

The CLI takes the rate from the run, so `--risk-free-rate` moves the backtest
Sharpe and the simulated Sharpe together.

## Trade Analysis

Detailed trade-level analysis including PnL statistics, holding periods, consecutive win/loss streaks, monthly/weekly returns, and per-symbol breakdowns.

```python
from quant_trading.backtest import analyze_trades, print_trade_analysis

analysis = analyze_trades(result)
print_trade_analysis(analysis)
```

The analysis is also available from the CLI:

```bash
quant-trading --offline --trade-analysis --symbols AAPL --days 120
```

This provides:
- **Overview**: Total trades, win rate, winning/losing trade counts
- **PnL Statistics**: Total/avg/median PnL, PnL of the positions that are still open, avg win/loss, largest win/loss, profit factor, expectancy
- **Holding Periods**: Average, median, min, max holding periods in days
- **Streaks**: Maximum consecutive wins/losses, current streak
- **Trade-Level Risk**: Annualized Sharpe and Sortino ratios of the per-trade return series, adjusted for the risk-free rate
- **Monthly/Weekly Returns**: Periodic return breakdowns
- **Per-Symbol Statistics**: Detailed breakdown by symbol

The trade-level Sharpe and Sortino are computed with the risk-free rate of the
run, so they are consistent with the Sharpe of the backtest itself. Pass the
rate explicitly to compute them with a different one:

```python
analysis = analyze_trades(result, risk_free_rate=0.05)
```

The CLI takes the rate from the run, so `--risk-free-rate` moves the backtest
Sharpe and the trade-level Sharpe together.

## Configuration

Create a `config.yaml` file:

```yaml
data:
  provider: "yfinance"
  cache_dir: "./data/cache"
  default_interval: "1d"
  default_period: "1y"

backtest:
  initial_capital: 100000.0
  commission: 0.001
  slippage: 0.0005
  risk_free_rate: 0.02
  periods_per_year: 252
  enable_stop_exits: false
  halt_on_portfolio_violation: false

risk:
  max_position_size: 0.1
  max_portfolio_risk: 0.02
  stop_loss_pct: 0.05
  take_profit_pct: 0.15
  max_drawdown: 0.20
  max_leverage: 1.0
  trailing_stop_pct: 0.0
  trailing_stop_activation_pct: 0.0

portfolio:
  rebalance_frequency: "monthly"
  max_positions: 20
  min_position_size: 0.01

logging_level: "INFO"
output_dir: "./output"
```

The `data` section configures the data layer of a run: the provider, the
cache directory, the bar interval and the history span. The `default_interval`
is the interval the run fetches with when no `--interval` flag is given, and
the `periods_per_year` follows the interval the data was actually fetched
with, so the metrics are annualized for the bars that were used.

Load in code:

```python
from quant_trading.config.settings import Config

config = Config.from_yaml("config.yaml")
```

A configuration that is handed to `run_backtest()` configures the run: the
`backtest` section provides the starting capital, the costs, the annualization
period and the engine switches, the `risk` section provides the limits of the
risk manager, and the `portfolio` section provides the limit on the number of
open positions.

```python
from quant_trading.backtest.engine import run_backtest
from quant_trading.config.settings import Config

config = Config.from_yaml("config.yaml")
result = run_backtest(
    strategy=strategy,
    symbols=["AAPL", "MSFT"],
    start=start,
    end=end,
    config=config,
)
```

The precedence is the same everywhere: a value that is passed explicitly wins
over the configured one, and the configured one wins over the built-in
default. `run_backtest(initial_capital=200000.0, config=config)` runs with
200000.0 even when the configuration asks for another amount, and a
configuration that says nothing about the starting capital runs with the
default of 100000.0. The configuration itself is never modified by a run.

A `DataConfig` only describes the data layer, so it leaves the backtest
settings, the risk limits and the position limit at their defaults.

## Risk Limits

`PortfolioLimit.check()` enforces the portfolio-level limits on every risk
check. Each breach is reported as a violation message, and
`RiskManager.check_portfolio()` turns those messages into a failed
`CheckResult`:

| Limit | Meaning | Default |
| --- | --- | --- |
| `max_positions` | Maximum number of open positions | `20` |
| `max_position_size` | Largest single position, as a fraction of the portfolio | `0.1` |
| `max_portfolio_risk` | Largest fraction of the portfolio value that may be at risk at once | `0.02` |
| `max_drawdown` | Drawdown from the peak that stops new positions | `0.20` |
| `max_leverage` | Largest gross exposure, as a multiple of the portfolio value | `1.0` |
| `stop_loss_pct` | Stop loss distance used to size the risk of each open position | `0.05` |

The risk of a position is the loss that would be realised if its planned stop
loss were hit: `size x entry price x stop_loss_pct`. The portfolio risk is the
sum of that risk over all open positions, expressed as a fraction of the
portfolio value. Measuring from the entry price keeps the risk committed to a
trade stable while the market moves.

Leverage is *gross* exposure: the absolute market value of every open position
divided by the portfolio value, so an equally sized long and short do not
cancel each other out.

`max_position_size` is measured on gross exposure as well, so a short position
is limited exactly like a long position of the same size. `PositionLimit`
applies the same rule to its `max_size` and `max_value` limits.

```python
from quant_trading.risk.limits import PortfolioLimit
from quant_trading.strategies.base import Position

limit = PortfolioLimit(max_portfolio_risk=0.02, max_leverage=1.0, max_position_size=1.0)
positions = {
    "AAPL": Position(symbol="AAPL", quantity=400, avg_price=150.0, current_price=150.0),
}
limit.check(positions, portfolio_value=100000.0, peak_value=100000.0)
# ['Portfolio risk 3.00% exceeds max 2.00%']
```

The risk budget is a portfolio-wide commitment, so it also bounds the gross
exposure that may be open at once: with the default `max_portfolio_risk` of
`0.02` and a `stop_loss_pct` of `0.05`, more than 40% of the portfolio value
may be open before the risk limit is breached. The portfolio risk, leverage,
position-count and drawdown limits are reported when a portfolio is checked;
the signal gate below is what rejects an individual order that would breach
them.

`RiskManager.check_signal()` gates a signal before it is traded. The gate
measures the exposure the position would carry *after* the trade: a trade
brings a position to its target, so the position size is checked on the
target when the position is below it, and on the exposure the position
already carries when it is above it. The risk budget and the leverage limit
are increased by the increment alone — the target less the exposure the
symbol already carries — so a position that is already part of the way to its
target is not charged twice for the exposure it holds. A position that is
below its target can therefore be topped up by a later signal.

The gate also enforces `max_positions`: a `"buy"` or a `"short"` signal that
would open a **new** position is rejected when the portfolio already holds
`max_positions` positions. A signal that tops up a position that is already
open does not add a position and stays allowed, and a `"buy"` that covers an
open short reduces the gross exposure instead of adding a position, so both
stay allowed too. The number of positions is counted on the risk manager's
current position view, which is refreshed by `update_portfolio_value()` and
kept current by `sync_position()` as trades are executed.

The gate enforces the drawdown limit as well: a signal that adds exposure is
rejected while the portfolio is in a breach of `max_drawdown`, which is the
rule the rebalancer already applied to its buys. A `"buy"` that covers an open
short and a `"sell"` reduce the exposure, so they stay allowed while the
breach lasts, and the positions that are already open are still closed by
their own exit signals. A `max_drawdown` of `0.0` disables the limit. The
drawdown the gate reads is the one of the risk manager's current view, which
is refreshed by `update_portfolio_value()` at the end of every bar, so a
breach that happens on a bar is seen by the gate on the next bar.

A breach of the drawdown limit stops the run only when
`halt_on_portfolio_violation` is set. The default is `false`, so a run that
falls into a breach keeps trading on the positions it already holds and
reports the breach in `portfolio_violations`:

```yaml
backtest:
  halt_on_portfolio_violation: true
```

The stop loss, the take profit and the trailing stop of a position are advisory
by default: the risk manager computes the levels, but nothing closes the
position because of them. See [Stop Exits](#stop-exits) for the switch that
turns them into real exits.

## Short Selling

The backtest engine can open and close short positions. A strategy asks for
one with the `"short"` action; a `"buy"` signal against an open short buys it
back, so a short is closed the same way a long is.

| Action | Effect |
| --- | --- |
| `buy` | Opens or adds to a long position. Against an open short it covers that short instead. |
| `sell` | Reduces or closes a long position. It is rejected when no long position is held. |
| `short` | Opens or adds to a short position. It is rejected while a long position is held. |
| `hold` | No order. |

```python
from quant_trading.strategies.base import Signal

short = Signal(symbol="AAPL", action="short", price=150.0, strength=1.0)
cover = Signal(symbol="AAPL", action="buy", price=140.0, strength=1.0)
```

A short is sized exactly like a long: the signal strength times the
`max_position_size` limit, less the gross exposure the symbol already
carries. It is gated by the same limits as a buy — the position size, the
portfolio risk budget and the `max_leverage` limit — and all of them are
measured on *gross* exposure, so a long and a short of the same size do not
cancel each other out. The sale credits its proceeds to the cash balance, so
a short is not limited by the cash on hand.

The trade log records what each trade did to the position: `buy` and `sell`
act on a long, `short` opens a short and `cover` closes one. A short keeps
the raw execution price as its cost basis, so the entry fee it pays is booked
as realized PnL on the `short` trade and the `cover` books the price move and
the cover fee. A fully liquidated short round trip therefore reconciles the
same way a long one does:

```python
final_value - initial_capital == sum(trades["pnl"])
```

The stop loss and take profit helpers of the risk manager follow the
direction of the position. A long's stop sits below its entry price and its
target above it; a short's stop sits above the entry price and its target
below it, and the price is compared against each level in the direction that
triggers it.

```python
from quant_trading.risk.manager import RiskManager
from quant_trading.strategies.base import Position

rm = RiskManager(stop_loss_pct=0.10, take_profit_pct=0.15)
rm.sync_position("AAPL", Position("AAPL", -100, 150.0, 150.0))
rm.get_position_stop_loss("AAPL")     # 165.0, above the entry price
rm.get_position_take_profit("AAPL")   # 127.5, below the entry price
rm.should_stop_loss("AAPL", 165.0)    # True
rm.should_take_profit("AAPL", 127.5)  # True
```

## Risk Attribution

The risk manager can decompose portfolio risk into per-position contributions
using historical simulation. This is useful for understanding which positions
drive portfolio risk and for building risk-balanced portfolios.

### Marginal and Component VaR

Marginal VaR measures how the portfolio VaR changes when a position's weight
is perturbed. Component VaR is the product of the position weight and its
marginal VaR. Because the VaR figures are reported as negative losses
(consistent with ``calculate_var``), the sum of component VaRs equals the
portfolio Expected Shortfall (CVaR) rather than the quantile-based VaR.

```python
from quant_trading.risk.manager import RiskManager
from quant_trading.strategies.base import Position
import pandas as pd
import numpy as np

rm = RiskManager(initial_capital=100000.0)
rm.update_portfolio_value(
    {
        "AAPL": Position("AAPL", 100, 150.0, 150.0),
        "MSFT": Position("MSFT", 100, 300.0, 300.0),
    },
    40000.0,
)

# Provide returns (or record them with record_return/record_returns)
np.random.seed(42)
returns = pd.DataFrame({
    "AAPL": np.random.normal(0.001, 0.02, 200),
    "MSFT": np.random.normal(0.001, 0.02, 200),
})

attribution = rm.calculate_risk_attribution(returns, confidence=0.95)
print(attribution.marginal_var)
print(attribution.component_var)
print(f"Portfolio VaR: {attribution.portfolio_var:.4f}")
print(f"Sum of Component VaR: {attribution.total_component_var():.4f}")
```

### Volatility Contributions

Each position's contribution to portfolio volatility is computed via the Euler
decomposition: contributionᵢ = weightᵢ × (Covᵢ · weights) / portfolio_vol.
The sum of contributions equals the total portfolio volatility.

```python
attribution = rm.calculate_risk_attribution(returns, confidence=0.95)
print(attribution.volatility_contributions)
print(f"Portfolio Volatility: {attribution.portfolio_volatility:.4f}")
print(f"Sum of Contributions: {attribution.total_volatility_contribution():.4f}")
```

### Equal Risk Contribution (ERC) Weights

ERC weights assign each position the same share of portfolio volatility. A
higher-volatility asset receives a smaller weight. This is solved iteratively
by scaling weights toward the target contribution.

```python
# Long-only ERC weights (default)
erc_weights = rm.suggest_erc_weights(returns, annualize=False, long_only=True)
print(erc_weights)
# Lower volatility assets receive higher weights
```

### Risk Budget Weights

Risk budgeting assigns each position a target risk contribution. The weights
are solved so that actual contributions match the budget.

```python
budget = {"AAPL": 0.6, "MSFT": 0.4}
rb_weights = rm.suggest_risk_budget_weights(budget, returns, annualize=False, long_only=True)
print(rb_weights)
```

The `RiskAttribution` object returned by `calculate_risk_attribution` also
provides a convenient `as_frame()` method for a per-position breakdown:

```python
frame = attribution.as_frame()
# Columns: weight, marginal_var, component_var, volatility_contribution
```

All functions support multiple confidence levels (90%, 95%, 99%), optional
annualization, configurable lookback windows, and both long-only and long-short
modes.

## Realized and Unrealized PnL

A run that ends with open positions has two kinds of PnL. The **realized** PnL
(`result.metrics.total_pnl`) is what the trade log booked: the PnL of the
completed round trips plus the entry fee of the shorts that are still open.
The **unrealized** PnL (`result.metrics.unrealized_pnl`) is the mark-to-market
PnL of the positions that are still open. The two halves explain the change of
the portfolio value:

```python
result.final_value - result.initial_capital == (
    result.metrics.total_pnl + result.metrics.unrealized_pnl
)
```

`result.unrealized_pnl` is the same figure, and it is `0.0` when the run ended
with every position closed. The CLI reports both halves next to the total
return, and the JSON output carries them as `total_pnl` and `unrealized_pnl`.
The same keys are present in every strategy entry of a **combined** run
(`--combined --output comparison.json`), so the identity can be read from
either output format.

The engine fills the unrealized PnL in because it is the only place that knows
the open positions. `calculate_backtest_metrics` sees an equity curve and a
trade log, and neither of them carries the market value of an open position,
so the field stays `0.0` when the function is called directly:

```python
from quant_trading.backtest.metrics import calculate_backtest_metrics

metrics = calculate_backtest_metrics(result.equity_curve, result.trades)
metrics.unrealized_pnl  # 0.0 - the function cannot know the open positions
```

This is not the same figure as `analysis.open_position_pnl` of the
[trade analysis](#trade-analysis), which is the part of the realized PnL that
the positions that are still open booked.

## Trailing Stops

A trailing stop follows the price of a position once it has moved far enough in
its favour. It sits `trailing_stop_pct` away from the best price the position
has reached: below the highest price for a long, above the lowest price for a
short. The stop only ratchets in the favourable direction, so it never gives
back ground it has already locked in.

Trailing stops are disabled by default (`trailing_stop_pct: 0.0`).
`trailing_stop_activation_pct` is how far the position must move in its favour,
as a fraction of its entry price, before the stop starts to trail.

```python
from quant_trading.risk.manager import RiskManager
from quant_trading.strategies.base import Position

rm = RiskManager(trailing_stop_pct=0.05)
rm.sync_position("AAPL", Position("AAPL", 100, 100.0, 100.0))
rm.update_trailing_stop("AAPL", 120.0)
rm.get_trailing_stop("AAPL")         # 114.0, 5% below the high of 120.0
rm.get_position_stop_loss("AAPL")    # 114.0, the trailing stop is the tighter one
```

The tighter of the two stops is always the one that is used: the higher level
for a long, the lower level for a short. A trailing stop that is still wider
than the fixed stop loss therefore leaves the fixed stop in place until the
price has moved far enough for the trailing stop to become the tighter one.

The risk manager is fed the prices it observes: `update_portfolio_value()` and
`sync_position()` both report the latest price of every position they know
about, so the trailing stop keeps following the market on their own. A caller
that tracks prices elsewhere can feed them in directly with
`update_trailing_stop(symbol, price)`.

## Stop Exits

The stop loss, the take profit and the trailing stop of a position are
computed by the risk manager, but they are advisory by default: the backtest
engine does not close a position because of them. `enable_stop_exits` turns
them into real exits.

```yaml
backtest:
  enable_stop_exits: true
```

With the exits on, every open position is measured against the levels the risk
manager computes for it after each bar, and the position is closed at that
bar's close when a level was reached:

- a long is closed when the close falls to (or below) its stop loss or rises
  to (or above) its take profit;
- a short is covered when the close rises to (or above) its stop loss or falls
  to (or below) its take profit.

The exit is an ordinary trade, so it is recorded in the trade log and the
accounting is unchanged: a run that is liquidated this way reconciles the same
way a run closed by a strategy signal does.

```python
final_value - initial_capital == sum(trades["pnl"])
```

The close is the price the engine knows on the bar, so no intrabar path is
assumed: a level that was crossed inside the bar is only acted on when the
close is on the other side of it. A trailing stop can therefore only be hit on
a bar *after* the one that ratcheted it, because the stop always sits below
the best price a long has reached (above it, for a short). The stop loss is
evaluated before the take profit, and a bar that reaches both closes the
position once, at that bar's close.

The exits are off by default, so a backtest that does not ask for them behaves
exactly as before. Note that a `stop_loss_pct` of `0.0` puts the stop of a
long at its entry price, so every close below the entry closes the position.

## Annualization Periods

The return, volatility, Sharpe, Sortino, Calmar and alpha figures are
annualized. `periods_per_year` controls how many periods make up a trading
year and defaults to `252` (daily bars). Use `52` for weekly bars or `12`
for monthly bars.

The same value is applied to every annualized metric, so the figures stay
mutually consistent:

```python
from quant_trading.backtest.metrics import calculate_backtest_metrics

metrics = calculate_backtest_metrics(equity_curve, periods_per_year=52)
```

It is configurable at every layer:

```python
from quant_trading.backtest.analysis import analyze_regimes, regime_for_backtest
from quant_trading.backtest.engine import BacktestEngine, run_backtest
from quant_trading.config.settings import BacktestConfig
from quant_trading.monte_carlo import run_monte_carlo
from quant_trading.optimization.grid_search import GridSearch
from quant_trading.optimization.walk_forward import WalkForwardOptimizer

# Configuration file / dataclass
config.backtest.periods_per_year = 52

# Backtest engine and convenience function
run_backtest(strategy, symbols, start, end, periods_per_year=52)
BacktestEngine(config=BacktestConfig(periods_per_year=52)).run(symbols, start, end)

# Optimizers and Monte Carlo simulation
GridSearch(..., periods_per_year=52)
WalkForwardOptimizer(..., periods_per_year=52)
run_monte_carlo(result, periods_per_year=52)

# Market regime analysis
analyze_regimes(result, periods_per_year=52)
regime_for_backtest(result, periods_per_year=52)
```

The CLI derives the value from `--interval` (252 for daily, 52 for weekly,
12 for monthly, and `252 * 390 / bar-minutes` for intraday intervals). Use
`--periods-per-year` to override it:

```bash
quant-trading --offline --interval 1wk
quant-trading --offline --interval 1wk --periods-per-year 52
```

## License

MIT License
