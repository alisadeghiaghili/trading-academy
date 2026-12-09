"""Technical analysis indicators.

Implemented with pandas/numpy ONLY — the package imports without the
TA-Lib C library installed. Wilder-style smoothing (RMA, the smoothing
Wilder defined in his books and used by reference platforms) is used for
RSI, ATR, ADX and Supertrend; SMA/EMA/MACD/Bollinger are unchanged.

These are educational indicators, not production trading signals.
"""

import numpy as np
import pandas as pd
from typing import Optional, Tuple


def _wilder_smooth(series: pd.Series, period: int) -> pd.Series:
    """Wilder's smoothing (Relative Moving Average, RMA).

    Equivalent to an EMA with alpha = 1/period, seeded with the simple
    average of the first ``period`` valid observations — the convention
    used by Wilder's original books and by reference platforms. NaN inputs
    are skipped (they do not advance the smoothing).
    """
    values = series.to_numpy(dtype=float)
    out = np.full(values.shape, np.nan)
    seed_sum = 0.0
    seed_count = 0
    prev = np.nan
    for i, v in enumerate(values):
        if np.isnan(v):
            continue
        if np.isnan(prev):
            seed_sum += v
            seed_count += 1
            if seed_count == period:
                prev = seed_sum / period
                out[i] = prev
            continue
        prev = (prev * (period - 1) + v) / period
        out[i] = prev
    return pd.Series(out, index=series.index)


def sma(series: pd.Series, period: int) -> pd.Series:
    """Simple Moving Average."""
    return series.rolling(window=period, min_periods=period).mean()


def ema(series: pd.Series, period: int) -> pd.Series:
    """Exponential Moving Average."""
    return series.ewm(span=period, adjust=False).mean()


def wma(series: pd.Series, period: int) -> pd.Series:
    """Weighted Moving Average."""
    weights = np.arange(1, period + 1)
    return series.rolling(window=period).apply(
        lambda x: np.dot(x, weights) / weights.sum(),
        raw=True
    )


def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """Relative Strength Index with Wilder smoothing.

    Average gains/losses use Wilder's smoothing (EMA with alpha = 1/period,
    seeded with the SMA of the first ``period`` values) so values match
    reference platforms. The previous simple-moving-average version is gone.
    A period with zero average losses yields 100 (no losses recorded).
    """
    delta = series.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)

    avg_gain = _wilder_smooth(gain, period)
    avg_loss = _wilder_smooth(loss, period)

    loss_safe = avg_loss.where(avg_loss != 0)
    rs = avg_gain / loss_safe
    rsi_value = 100.0 - (100.0 / (1.0 + rs))
    # Zero-loss periods -> 100; warm-up periods stay NaN.
    rsi_value = rsi_value.fillna(100.0).where(avg_gain.notna())
    return rsi_value


def macd(
    series: pd.Series,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9
) -> Tuple[pd.Series, pd.Series, pd.Series]:
    """MACD - Moving Average Convergence Divergence."""
    ema_fast = ema(series, fast)
    ema_slow = ema(series, slow)
    macd_line = ema_fast - ema_slow
    signal_line = ema(macd_line, signal)
    histogram = macd_line - signal_line
    return macd_line, signal_line, histogram


def bollinger_bands(
    series: pd.Series,
    period: int = 20,
    std_dev: float = 2.0
) -> Tuple[pd.Series, pd.Series, pd.Series]:
    """Bollinger Bands."""
    middle = sma(series, period)
    std = series.rolling(window=period).std()
    upper = middle + (std * std_dev)
    lower = middle - (std * std_dev)
    return upper, middle, lower


def atr(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    period: int = 14
) -> pd.Series:
    """Average True Range with Wilder smoothing.

    Uses Wilder's RMA (consistent with RSI/ADX/Supertrend in this module)
    instead of the previous simple rolling mean, matching the standard
    Wilder ATR definition.
    """
    prev_close = close.shift()
    tr1 = high - low
    tr2 = (high - prev_close).abs()
    tr3 = (low - prev_close).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    return _wilder_smooth(tr, period)


def stochastic(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    k_period: int = 14,
    d_period: int = 3
) -> Tuple[pd.Series, pd.Series]:
    """Stochastic Oscillator."""
    lowest_low = low.rolling(window=k_period).min()
    highest_high = high.rolling(window=k_period).max()
    k = 100 * ((close - lowest_low) / (highest_high - lowest_low))
    d = k.rolling(window=d_period).mean()
    return k, d


def adx(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    period: int = 14
) -> pd.Series:
    """Average Directional Index (Wilder), pure pandas/numpy.

    Replaces the previous TA-Lib binding (the only talib usage in the
    package). Standard Wilder construction:
      - +DM/-DM: directional moves, zeroed when the opposing move is larger.
      - True range, +DM and -DM smoothed with Wilder's RMA.
      - +DI = 100 * smoothed(+DM) / smoothed(TR); -DI likewise.
      - DX = 100 * |+DI - -DI| / (+DI + -DI); ADX = Wilder smoothing of DX.
    """
    up = high.diff()
    down = -low.diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=high.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=high.index)

    prev_close = close.shift()
    tr1 = high - low
    tr2 = (high - prev_close).abs()
    tr3 = (low - prev_close).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

    atr_smoothed = _wilder_smooth(tr, period)
    plus_di = 100.0 * _wilder_smooth(plus_dm, period) / atr_smoothed
    minus_di = 100.0 * _wilder_smooth(minus_dm, period) / atr_smoothed

    di_sum = plus_di + minus_di
    di_diff = (plus_di - minus_di).abs()
    dx = 100.0 * di_diff / di_sum.where(di_sum != 0)

    return _wilder_smooth(dx, period)


def obv(close: pd.Series, volume: pd.Series) -> pd.Series:
    """On Balance Volume."""
    direction = np.where(close > close.shift(), 1, np.where(close < close.shift(), -1, 0))
    return (volume * direction).cumsum()


def vwap(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    volume: pd.Series
) -> pd.Series:
    """Volume Weighted Average Price."""
    typical_price = (high + low + close) / 3
    return (typical_price * volume).cumsum() / volume.cumsum()


def ichimoku(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    tenkan: int = 9,
    kijun: int = 26,
    senkou_b: int = 52,
    displacement: int = 26
) -> dict:
    """Ichimoku Cloud."""
    tenkan_sen = (high.rolling(tenkan).max() + low.rolling(tenkan).min()) / 2
    kijun_sen = (high.rolling(kijun).max() + low.rolling(kijun).min()) / 2
    senkou_a = ((tenkan_sen + kijun_sen) / 2).shift(displacement)
    senkou_b = ((high.rolling(senkou_b).max() + low.rolling(senkou_b).min()) / 2).shift(displacement)
    chikou = close.shift(-displacement)

    return {
        "tenkan_sen": tenkan_sen,
        "kijun_sen": kijun_sen,
        "senkou_span_a": senkou_a,
        "senkou_span_b": senkou_b,
        "chikou_span": chikou,
    }


def supertrend(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    period: int = 10,
    multiplier: float = 3.0
) -> Tuple[pd.Series, pd.Series]:
    """Supertrend indicator (standard algorithm).

    - ATR bands around the midpoint (high + low) / 2; ATR via Wilder
      smoothing (see :func:`atr`).
    - Final bands ratchet with the trend:
        final_upper = raw_upper if (raw_upper < prev_final_upper or
                        prev_close > prev_final_upper) else prev_final_upper
        final_lower = raw_lower if (raw_lower > prev_final_lower or
                        prev_close < prev_final_lower) else prev_final_lower
    - The trend flips when the close crosses the previous final band
      (+1 up, -1 down); the supertrend line is the lower band in uptrends
      and the upper band in downtrends. Values are NaN until the ATR
      warm-up completes.
    """
    atr_values = atr(high, low, close, period)
    hl2 = (high + low) / 2

    raw_upper = hl2 + (multiplier * atr_values)
    raw_lower = hl2 - (multiplier * atr_values)

    n = len(close)
    supertrend_values = np.full(n, np.nan)
    direction_values = np.zeros(n, dtype=int)

    prev_upper = np.nan
    prev_lower = np.nan
    prev_trend = 0
    prev_close_val = np.nan

    for i in range(n):
        ru = raw_upper.iloc[i]
        rl = raw_lower.iloc[i]
        c = close.iloc[i]
        if np.isnan(ru) or np.isnan(rl) or np.isnan(c):
            continue

        if np.isnan(prev_upper):
            final_upper = ru
            final_lower = rl
            trend = 1 if c >= hl2.iloc[i] else -1
        else:
            final_upper = ru if (ru < prev_upper or prev_close_val > prev_upper) else prev_upper
            final_lower = rl if (rl > prev_lower or prev_close_val < prev_lower) else prev_lower
            trend = prev_trend
            if c > prev_upper:
                trend = 1
            elif c < prev_lower:
                trend = -1

        supertrend_values[i] = final_lower if trend == 1 else final_upper
        direction_values[i] = trend

        prev_upper = final_upper
        prev_lower = final_lower
        prev_trend = trend
        prev_close_val = c

    supertrend_series = pd.Series(supertrend_values, index=close.index)
    direction_series = pd.Series(direction_values, index=close.index)
    return supertrend_series, direction_series


def donchian_channels(
    high: pd.Series,
    low: pd.Series,
    period: int = 20
) -> Tuple[pd.Series, pd.Series, pd.Series]:
    """Donchian Channels."""
    upper = high.rolling(window=period).max()
    lower = low.rolling(window=period).min()
    middle = (upper + lower) / 2
    return upper, middle, lower


def keltner_channels(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    period: int = 20,
    multiplier: float = 2.0
) -> Tuple[pd.Series, pd.Series, pd.Series]:
    """Keltner Channels."""
    ema_values = ema(close, period)
    atr_values = atr(high, low, close, period)

    upper = ema_values + (multiplier * atr_values)
    lower = ema_values - (multiplier * atr_values)
    middle = ema_values

    return upper, middle, lower


def pivot_points(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series
) -> dict:
    """Standard Pivot Points."""
    pp = (high + low + close) / 3
    r1 = 2 * pp - low
    s1 = 2 * pp - high
    r2 = pp + (high - low)
    s2 = pp - (high - low)
    r3 = high + 2 * (pp - low)
    s3 = low - 2 * (high - pp)

    return {
        "pivot": pp,
        "r1": r1, "r2": r2, "r3": r3,
        "s1": s1, "s2": s2, "s3": s3,
    }


def fibonacci_retracement(high: float, low: float) -> dict:
    """Fibonacci Retracement Levels."""
    diff = high - low
    return {
        "0.0": high,
        "0.236": high - 0.236 * diff,
        "0.382": high - 0.382 * diff,
        "0.5": high - 0.5 * diff,
        "0.618": high - 0.618 * diff,
        "0.786": high - 0.786 * diff,
        "1.0": low,
    }


def detect_trend(
    series: pd.Series,
    short_period: int = 20,
    long_period: int = 50
) -> pd.Series:
    """Detect trend direction (1=up, -1=down, 0=sideways)."""
    sma_short = sma(series, short_period)
    sma_long = sma(series, long_period)

    trend = pd.Series(0, index=series.index)
    trend[sma_short > sma_long] = 1
    trend[sma_short < sma_long] = -1
    return trend


def support_resistance(
    close: pd.Series,
    window: int = 20,
    min_touches: int = 2
) -> Tuple[list, list]:
    """Detect support and resistance levels using past data only.

    A bar counts as a local high/low when it is the extreme of the TRAILING
    window of ``window`` bars ending at (and including) that bar — the
    previous ``rolling(center=True)`` implementation looked into the future
    and is gone.
    """
    highs = close.rolling(window=window, min_periods=window).max() == close
    lows = close.rolling(window=window, min_periods=window).min() == close

    resistance_levels = close[highs].value_counts()
    support_levels = close[lows].value_counts()

    resistance = resistance_levels[resistance_levels >= min_touches].index.tolist()
    support = support_levels[support_levels >= min_touches].index.tolist()

    return sorted(resistance, reverse=True), sorted(support)


# Pattern Recognition
def detect_doji(open_: pd.Series, high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    """Detect Doji candlestick pattern."""
    body = (close - open_).abs()
    range_ = high - low
    return (body / range_ < 0.1).astype(int)


def detect_hammer(open_: pd.Series, high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    """Detect Hammer candlestick pattern."""
    body = (close - open_).abs()
    lower_shadow = np.where(close > open_, open_ - low, close - low)
    upper_shadow = np.where(close > open_, high - close, high - open_)
    return ((lower_shadow > 2 * body) & (upper_shadow < body)).astype(int)


def detect_engulfing(
    open_: pd.Series,
    close: pd.Series,
    prev_open: pd.Series,
    prev_close: pd.Series
) -> pd.Series:
    """Detect Bullish/Bearish Engulfing pattern.

    Returns a pd.Series indexed like the input: 1 = bullish engulfing,
    -1 = bearish engulfing, 0 = none. (Previously returned a raw
    np.ndarray, which broke index alignment for callers.)
    """
    bullish = (prev_close < prev_open) & (close > open_) & (close > prev_open) & (open_ < prev_close)
    bearish = (prev_close > prev_open) & (close < open_) & (close < prev_open) & (open_ > prev_close)

    result = pd.Series(0, index=close.index, dtype="int64")
    result[bullish] = 1
    result[bearish] = -1
    return result


def add_all_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Add all common indicators to DataFrame."""
    df = df.copy()

    # Ensure required columns
    required = ["open", "high", "low", "close", "volume"]
    for col in required:
        if col not in df.columns:
            raise ValueError(f"Missing required column: {col}")

    # Trend
    df["sma_20"] = sma(df["close"], 20)
    df["sma_50"] = sma(df["close"], 50)
    df["sma_200"] = sma(df["close"], 200)
    df["ema_12"] = ema(df["close"], 12)
    df["ema_26"] = ema(df["close"], 26)
    df["ema_50"] = ema(df["close"], 50)

    # Momentum
    df["rsi_14"] = rsi(df["close"], 14)
    df["macd"], df["macd_signal"], df["macd_hist"] = macd(df["close"])

    # Volatility
    df["bb_upper"], df["bb_middle"], df["bb_lower"] = bollinger_bands(df["close"])
    df["atr_14"] = atr(df["high"], df["low"], df["close"])

    # Volume
    df["obv"] = obv(df["close"], df["volume"])
    df["vwap"] = vwap(df["high"], df["low"], df["close"], df["volume"])

    # Trend
    df["adx_14"] = adx(df["high"], df["low"], df["close"])
    df["supertrend"], df["supertrend_dir"] = supertrend(df["high"], df["low"], df["close"])

    # Channels
    df["dc_upper"], df["dc_middle"], df["dc_lower"] = donchian_channels(df["high"], df["low"])
    df["kc_upper"], df["kc_middle"], df["kc_lower"] = keltner_channels(df["high"], df["low"], df["close"])

    return df