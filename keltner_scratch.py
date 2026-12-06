import numpy as np
import pandas as pd


def make_df(closes):
    closes = list(closes)
    n = len(closes)
    high = [c * 1.001 for c in closes]
    low = [c * 0.999 for c in closes]
    idx = pd.date_range("2021-01-01", periods=n, freq="D")
    return pd.DataFrame({"open": closes, "high": high, "low": low, "close": closes,
                         "volume": [1_000_000.0] * n}, index=idx)


def chande_kroll(df, p=10, q=9, r=9, m=1.0):
    high = df["high"]
    low = df["low"]
    close = df["close"]
    prev_close = close.shift(1)
    tr = pd.concat([(high - low), (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    atr = tr.rolling(r).mean()
    first_high_stop = high.rolling(p).max() - m * atr
    first_low_stop = low.rolling(p).min() + m * atr
    long_stop = first_high_stop.rolling(q).max()
    short_stop = first_low_stop.rolling(q).min()
    return long_stop, short_stop, atr


def signals(closes, p=10, q=9, r=9, m=1.0):
    df = make_df(closes)
    long_stop, short_stop, atr = chande_kroll(df, p, q, r, m)
    close = df["close"]
    out = []
    c = close.iloc[-1]; cp = close.iloc[-2]
    ls = long_stop.iloc[-1]; lsp = long_stop.iloc[-2]
    ss = short_stop.iloc[-1]; ssp = short_stop.iloc[-2]
    if not (np.isfinite(c) and np.isfinite(cp) and np.isfinite(ls) and np.isfinite(ss)):
        return "nan", (c, cp, ls, lsp, ss, ssp, atr.iloc[-1])
    if cp <= ssp and c > ss:
        out.append(("buy", c, ss, ls, atr.iloc[-1]))
    if cp >= lsp and c < ls:
        out.append(("sell", c, ss, ls, atr.iloc[-1]))
    return out, (c, cp, ls, lsp, ss, ssp, atr.iloc[-1])


# Downtrend then jump up -> expect buy
down = [200 - 10 * i for i in range(20)] + [160]
print("DOWN+JUMP:", signals(down))

# Uptrend then drop -> expect sell
up = [100 + 10 * i for i in range(20)] + [150]
print("UP+DROP:", signals(up))

# Flat
print("FLAT:", signals([100.0] * 30))