"""Scratch script to verify Keltner Channel numeric values for tests."""

import numpy as np
import pandas as pd

from quant_trading.strategies.examples import KeltnerChannelStrategy


def create_kc_data(symbol: str, closes: list[float], highs: list[float] | None = None, lows: list[float] | None = None) -> pd.DataFrame:
    """Create deterministic OHLC data for Keltner Channel tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    if highs is None:
        highs = [c + 0.5 for c in closes]
    if lows is None:
        lows = [c - 0.5 for c in closes]
    return pd.DataFrame({"close": closes, "high": highs, "low": lows}, index=dates)


# Test buy signal: price breaks above upper channel
# Strategy: create stable ATR first, then a sharp price move that doesn't affect ATR much
# Use ema_period=5, atr_period=10 (larger ATR period so it changes slowly)

print("=== Testing BUY signal (upper channel breakout) ===")
strategy = KeltnerChannelStrategy(ema_period=5, atr_period=10, multiplier=2.0)

# 20 bars of stable prices, then a sharp spike
# ATR period is 10, so last 10 bars determine ATR
# First 10 bars: stable at 100.0
# Next 10 bars: stable at 100.0 (ATR will be 1.0)
# Then spike to 115.0
closes = [100.0] * 20 + [115.0]
highs = [c + 0.5 for c in closes]
lows = [c - 0.5 for c in closes]

data = {"AAPL": create_kc_data("AAPL", closes, highs, lows)}
signals = strategy.generate_signals(data)
print(f"Signals: {len(signals)}")
if signals:
    s = signals[0]
    print(f"  Action: {s.action}")
    print(f"  Price: {s.price}")
    print(f"  Strength: {s.strength}")
    print(f"  EMA: {s.metadata['ema']}")
    print(f"  Upper Channel: {s.metadata['upper_channel']}")
    print(f"  Lower Channel: {s.metadata['lower_channel']}")
    print(f"  ATR: {s.metadata['atr']}")
    print(f"  Signal Type: {s.metadata['signal_type']}")

# Manual calculation
df = data["AAPL"]
close = df["close"]
ema = close.ewm(span=5, adjust=False).mean()
high = df["high"]
low = df["low"]
prev_close = close.shift(1)
tr1 = high - low
tr2 = (high - prev_close).abs()
tr3 = (low - prev_close).abs()
true_range = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
atr = true_range.rolling(window=10).mean()
upper = ema + 2.0 * atr
lower = ema - 2.0 * atr
print(f"Prev price: {close.iloc[-2]}, Current price: {close.iloc[-1]}")
print(f"Prev upper: {upper.iloc[-2]}, Current upper: {upper.iloc[-1]}")
print(f"Prev lower: {lower.iloc[-2]}, Current lower: {lower.iloc[-1]}")
print(f"Prev price <= Prev upper: {close.iloc[-2] <= upper.iloc[-2]}")
print(f"Current price > Current upper: {close.iloc[-1] > upper.iloc[-1]}")

print("\n=== Testing SELL signal (lower channel breakout) ===")
# 20 bars of stable prices, then a sharp drop
closes2 = [100.0] * 20 + [85.0]
highs2 = [c + 0.5 for c in closes2]
lows2 = [c - 0.5 for c in closes2]

data2 = {"AAPL": create_kc_data("AAPL", closes2, highs2, lows2)}
signals2 = strategy.generate_signals(data2)
print(f"Signals: {len(signals2)}")
if signals2:
    s = signals2[0]
    print(f"  Action: {s.action}")
    print(f"  Price: {s.price}")
    print(f"  Strength: {s.strength}")
    print(f"  EMA: {s.metadata['ema']}")
    print(f"  Upper Channel: {s.metadata['upper_channel']}")
    print(f"  Lower Channel: {s.metadata['lower_channel']}")
    print(f"  ATR: {s.metadata['atr']}")
    print(f"  Signal Type: {s.metadata['signal_type']}")

# Manual calculation
df2 = data2["AAPL"]
close2 = df2["close"]
ema2 = close2.ewm(span=5, adjust=False).mean()
high2 = df2["high"]
low2 = df2["low"]
prev_close2 = close2.shift(1)
tr1_2 = high2 - low2
tr2_2 = (high2 - prev_close2).abs()
tr3_2 = (low2 - prev_close2).abs()
true_range2 = pd.concat([tr1_2, tr2_2, tr3_2], axis=1).max(axis=1)
atr2 = true_range2.rolling(window=10).mean()
upper2 = ema2 + 2.0 * atr2
lower2 = ema2 - 2.0 * atr2
print(f"Prev price: {close2.iloc[-2]}, Current price: {close2.iloc[-1]}")
print(f"Prev upper: {upper2.iloc[-2]}, Current upper: {upper2.iloc[-1]}")
print(f"Prev lower: {lower2.iloc[-2]}, Current lower: {lower2.iloc[-1]}")
print(f"Prev price >= Prev lower: {close2.iloc[-2] >= lower2.iloc[-2]}")
print(f"Current price < Current lower: {close2.iloc[-1] < lower2.iloc[-1]}")

print("\n=== Testing MIDDLE CROSS buy signal ===")
strategy_mid = KeltnerChannelStrategy(ema_period=5, atr_period=10, multiplier=2.0, use_middle_cross=True)
# Price crosses above EMA after stable period
closes3 = [100.0] * 15 + [100.0, 100.5, 101.0, 101.5, 102.0]
highs3 = [c + 0.5 for c in closes3]
lows3 = [c - 0.5 for c in closes3]

data3 = {"AAPL": create_kc_data("AAPL", closes3, highs3, lows3)}
signals3 = strategy_mid.generate_signals(data3)
print(f"Signals: {len(signals3)}")
for s in signals3:
    print(f"  Action: {s.action}, Price: {s.price}, Strength: {s.strength}, Type: {s.metadata['signal_type']}")

print("\n=== Testing MIDDLE CROSS sell signal ===")
# Price crosses below EMA after stable period
closes4 = [100.0] * 15 + [100.0, 99.5, 99.0, 98.5, 98.0]
highs4 = [c + 0.5 for c in closes4]
lows4 = [c - 0.5 for c in closes4]

data4 = {"AAPL": create_kc_data("AAPL", closes4, highs4, lows4)}
signals4 = strategy_mid.generate_signals(data4)
print(f"Signals: {len(signals4)}")
for s in signals4:
    print(f"  Action: {s.action}, Price: {s.price}, Strength: {s.strength}, Type: {s.metadata['signal_type']}")

print("\n=== Testing no crossover (steady trend) ===")
closes5 = [100.0 + i * 0.1 for i in range(25)]  # Slow steady uptrend
highs5 = [c + 0.5 for c in closes5]
lows5 = [c - 0.5 for c in closes5]

data5 = {"AAPL": create_kc_data("AAPL", closes5, highs5, lows5)}
signals5 = strategy.generate_signals(data5)
print(f"Signals: {len(signals5)}")

print("\n=== Testing flat data (no signal) ===")
closes6 = [100.0] * 25
highs6 = [c + 0.5 for c in closes6]
lows6 = [c - 0.5 for c in closes6]

data6 = {"AAPL": create_kc_data("AAPL", closes6, highs6, lows6)}
signals6 = strategy.generate_signals(data6)
print(f"Signals: {len(signals6)}")

print("\n=== Testing multiple symbols ===")
data_multi = {
    "AAPL": create_kc_data("AAPL", closes, highs, lows),  # buy
    "MSFT": create_kc_data("MSFT", closes2, highs2, lows2),  # sell
}
signals_multi = strategy.generate_signals(data_multi)
print(f"Signals: {len(signals_multi)}")
for s in signals_multi:
    print(f"  {s.symbol}: {s.action}, Price: {s.price}, Strength: {s.strength}")

print("\n=== Testing NaN last close ===")
closes_nan = [100.0] * 21 + [float("nan")]
highs_nan = [c + 0.5 if not np.isnan(c) else float("nan") for c in closes_nan]
lows_nan = [c - 0.5 if not np.isnan(c) else float("nan") for c in closes_nan]

data_nan = {"AAPL": create_kc_data("AAPL", closes_nan, highs_nan, lows_nan)}
signals_nan = strategy.generate_signals(data_nan)
print(f"Signals: {len(signals_nan)}")

print("\n=== Testing NaN interior (propagates to indicator) ===")
# NaN in the middle will propagate to EMA/ATR
closes_nan2 = [100.0] * 10 + [float("nan")] + [100.0] * 10
highs_nan2 = [c + 0.5 if not np.isnan(c) else float("nan") for c in closes_nan2]
lows_nan2 = [c - 0.5 if not np.isnan(c) else float("nan") for c in closes_nan2]

data_nan2 = {"AAPL": create_kc_data("AAPL", closes_nan2, highs_nan2, lows_nan2)}
signals_nan2 = strategy.generate_signals(data_nan2)
print(f"Signals: {len(signals_nan2)}")

print("\n=== Testing default periods (ema=20, atr=10) ===")
strategy_default = KeltnerChannelStrategy()
# Need 21 bars minimum
closes_def = [100.0] * 25
highs_def = [c + 0.5 for c in closes_def]
lows_def = [c - 0.5 for c in closes_def]

data_def = {"AAPL": create_kc_data("AAPL", closes_def, highs_def, lows_def)}
signals_def = strategy_default.generate_signals(data_def)
print(f"Signals: {len(signals_def)}")

print("\n=== Testing insufficient data ===")
closes_insuff = [100.0] * 10  # Less than min_required=21
highs_insuff = [c + 0.5 for c in closes_insuff]
lows_insuff = [c - 0.5 for c in closes_insuff]

data_insuff = {"AAPL": create_kc_data("AAPL", closes_insuff, highs_insuff, lows_insuff)}
signals_insuff = strategy_default.generate_signals(data_insuff)
print(f"Signals: {len(signals_insuff)}")

# Now let's capture the exact numeric values for the test
print("\n=== EXACT VALUES FOR BUY TEST ===")
# 20 stable bars @ 100, then spike to 115
# min_required = max(5, 10) + 1 = 11, so we need at least 11 bars
# With 21 bars (20 stable + 1 spike), we have enough
strategy = KeltnerChannelStrategy(ema_period=5, atr_period=10, multiplier=2.0)
closes = [100.0] * 20 + [115.0]
highs = [c + 0.5 for c in closes]
lows = [c - 0.5 for c in closes]
data = {"AAPL": create_kc_data("AAPL", closes, highs, lows)}

df = data["AAPL"]
close = df["close"]
ema = close.ewm(span=5, adjust=False).mean()
high = df["high"]
low = df["low"]
prev_close = close.shift(1)
tr1 = high - low
tr2 = (high - prev_close).abs()
tr3 = (low - prev_close).abs()
true_range = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
atr = true_range.rolling(window=10).mean()
upper = ema + 2.0 * atr
lower = ema - 2.0 * atr

print(f"Price: {close.iloc[-1]}")
print(f"EMA: {ema.iloc[-1]}")
print(f"ATR: {atr.iloc[-1]}")
print(f"Upper: {upper.iloc[-1]}")
print(f"Lower: {lower.iloc[-1]}")
strength = min(1.0, (close.iloc[-1] - upper.iloc[-1]) / upper.iloc[-1] * 10 + 0.5)
print(f"Strength: {strength}")

print("\n=== EXACT VALUES FOR SELL TEST ===")
closes2 = [100.0] * 20 + [85.0]
highs2 = [c + 0.5 for c in closes2]
lows2 = [c - 0.5 for c in closes2]
data2 = {"AAPL": create_kc_data("AAPL", closes2, highs2, lows2)}

df2 = data2["AAPL"]
close2 = df2["close"]
ema2 = close2.ewm(span=5, adjust=False).mean()
high2 = df2["high"]
low2 = df2["low"]
prev_close2 = close2.shift(1)
tr1_2 = high2 - low2
tr2_2 = (high2 - prev_close2).abs()
tr3_2 = (low2 - prev_close2).abs()
true_range2 = pd.concat([tr1_2, tr2_2, tr3_2], axis=1).max(axis=1)
atr2 = true_range2.rolling(window=10).mean()
upper2 = ema2 + 2.0 * atr2
lower2 = ema2 - 2.0 * atr2

print(f"Price: {close2.iloc[-1]}")
print(f"EMA: {ema2.iloc[-1]}")
print(f"ATR: {atr2.iloc[-1]}")
print(f"Upper: {upper2.iloc[-1]}")
print(f"Lower: {lower2.iloc[-1]}")
strength2 = min(1.0, (lower2.iloc[-1] - close2.iloc[-1]) / lower2.iloc[-1] * 10 + 0.5)
print(f"Strength: {strength2}")

print("\n=== EXACT VALUES FOR MIDDLE CROSS BUY ===")
strategy_mid = KeltnerChannelStrategy(ema_period=5, atr_period=10, multiplier=2.0, use_middle_cross=True)
closes3 = [100.0] * 15 + [100.0, 100.5, 101.0, 101.5, 102.0]
highs3 = [c + 0.5 for c in closes3]
lows3 = [c - 0.5 for c in closes3]
data3 = {"AAPL": create_kc_data("AAPL", closes3, highs3, lows3)}

df3 = data3["AAPL"]
close3 = df3["close"]
ema3 = close3.ewm(span=5, adjust=False).mean()
high3 = df3["high"]
low3 = df3["low"]
prev_close3 = close3.shift(1)
tr1_3 = high3 - low3
tr2_3 = (high3 - prev_close3).abs()
tr3_3 = (low3 - prev_close3).abs()
true_range3 = pd.concat([tr1_3, tr2_3, tr3_3], axis=1).max(axis=1)
atr3 = true_range3.rolling(window=10).mean()
upper3 = ema3 + 2.0 * atr3
lower3 = ema3 - 2.0 * atr3

print(f"Price: {close3.iloc[-1]}")
print(f"EMA: {ema3.iloc[-1]}")
print(f"ATR: {atr3.iloc[-1]}")
print(f"Upper: {upper3.iloc[-1]}")
print(f"Lower: {lower3.iloc[-1]}")
strength3 = min(1.0, (close3.iloc[-1] - ema3.iloc[-1]) / ema3.iloc[-1] * 10 + 0.5)
print(f"Strength: {strength3}")

print("\n=== EXACT VALUES FOR MIDDLE CROSS SELL ===")
closes4 = [100.0] * 15 + [100.0, 99.5, 99.0, 98.5, 98.0]
highs4 = [c + 0.5 for c in closes4]
lows4 = [c - 0.5 for c in closes4]
data4 = {"AAPL": create_kc_data("AAPL", closes4, highs4, lows4)}

df4 = data4["AAPL"]
close4 = df4["close"]
ema4 = close4.ewm(span=5, adjust=False).mean()
high4 = df4["high"]
low4 = df4["low"]
prev_close4 = close4.shift(1)
tr1_4 = high4 - low4
tr2_4 = (high4 - prev_close4).abs()
tr3_4 = (low4 - prev_close4).abs()
true_range4 = pd.concat([tr1_4, tr2_4, tr3_4], axis=1).max(axis=1)
atr4 = true_range4.rolling(window=10).mean()
upper4 = ema4 + 2.0 * atr4
lower4 = ema4 - 2.0 * atr4

print(f"Price: {close4.iloc[-1]}")
print(f"EMA: {ema4.iloc[-1]}")
print(f"ATR: {atr4.iloc[-1]}")
print(f"Upper: {upper4.iloc[-1]}")
print(f"Lower: {lower4.iloc[-1]}")
strength4 = min(1.0, (ema4.iloc[-1] - close4.iloc[-1]) / ema4.iloc[-1] * 10 + 0.5)
print(f"Strength: {strength4}")
