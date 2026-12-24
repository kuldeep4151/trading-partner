"""Indicators. Each value on day t uses only days up to and including t."""

from __future__ import annotations

import numpy as np
import pandas as pd


def sma(values: pd.Series, days: int) -> pd.Series:
    """Simple moving average including the current day. Empty until `days` values exist."""
    return values.rolling(days, min_periods=days).mean()


def average_volume_before(volume: pd.Series, days: int) -> pd.Series:
    """Average volume of the `days` days before each day, not including that day."""
    return volume.rolling(days, min_periods=days).mean().shift(1)


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Wilder's RSI.

    The first value is on the day with `period` price changes behind it. It is
    seeded with the simple average gain and loss of those changes, then each
    day's average is (previous average x (period - 1) + today's change) / period.
    With no losses in the average RSI is 100, or 50 if price did not move at all.

    Wilder smoothing remembers every earlier price, so the backtest and the live
    app must start it from the same history to agree.
    """
    closes = close.to_numpy(dtype=float)
    out = np.full(len(closes), np.nan)
    if len(closes) <= period:
        return pd.Series(out, index=close.index)
    changes = np.diff(closes)
    gains = np.clip(changes, 0, None)
    losses = np.clip(-changes, 0, None)
    avg_gain = gains[:period].mean()
    avg_loss = losses[:period].mean()
    out[period] = _rsi_value(avg_gain, avg_loss)
    for i in range(period, len(changes)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        out[i + 1] = _rsi_value(avg_gain, avg_loss)
    return pd.Series(out, index=close.index)


def _rsi_value(avg_gain: float, avg_loss: float) -> float:
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    return 100 - 100 / (1 + avg_gain / avg_loss)


def ema(values: pd.Series, days: int) -> pd.Series:
    """Exponential moving average, seeded with the simple average of the first `days` values."""
    x = values.to_numpy(dtype=float)
    out = np.full(len(x), np.nan)
    if len(x) < days:
        return pd.Series(out, index=values.index)
    k = 2 / (days + 1)
    out[days - 1] = x[:days].mean()
    for i in range(days, len(x)):
        out[i] = x[i] * k + out[i - 1] * (1 - k)
    return pd.Series(out, index=values.index)


def macd(close: pd.Series, fast: int, slow: int, signal: int) -> tuple[pd.Series, pd.Series]:
    """MACD line (fast EMA − slow EMA) and its signal line (EMA of the MACD line)."""
    line = ema(close, fast) - ema(close, slow)
    valid = line.dropna()
    signal_line = pd.Series(np.nan, index=close.index)
    signal_line.loc[valid.index] = ema(valid, signal).to_numpy()
    return line, signal_line


def bollinger_width(close: pd.Series, days: int, std: float) -> pd.Series:
    """(upper − lower) ÷ middle band, with the population standard deviation."""
    middle = close.rolling(days, min_periods=days).mean()
    sd = close.rolling(days, min_periods=days).std(ddof=0)
    return (2 * std * sd) / middle


def squeeze(width: pd.Series, window: int, percentile: float) -> pd.Series:
    """True on days whose width is at or below the given percentile of the `window` days ending that day."""
    limit = width.rolling(window, min_periods=window).quantile(percentile / 100, interpolation="linear")
    return (width <= limit) & limit.notna()


def atr(high: pd.Series, low: pd.Series, close: pd.Series, days: int) -> pd.Series:
    """Wilder's average true range, seeded with the simple average of the first `days` true ranges."""
    tr = _true_range(high, low, close)
    return pd.Series(_wilder(tr, days), index=close.index)


def adx(high: pd.Series, low: pd.Series, close: pd.Series, days: int) -> pd.Series:
    """Wilder's ADX. The first value needs about 2 × days candles."""
    h, lo = high.to_numpy(dtype=float), low.to_numpy(dtype=float)
    up = np.r_[np.nan, h[1:] - h[:-1]]
    down = np.r_[np.nan, lo[:-1] - lo[1:]]
    plus_dm = np.where((up > down) & (up > 0), up, 0.0)
    minus_dm = np.where((down > up) & (down > 0), down, 0.0)
    plus_dm[0] = minus_dm[0] = np.nan
    tr = _true_range(high, low, close)
    tr[0] = np.nan
    atr_ = _wilder(tr, days, skip_first=True)
    plus_di = 100 * _wilder(plus_dm, days, skip_first=True) / atr_
    minus_di = 100 * _wilder(minus_dm, days, skip_first=True) / atr_
    total = plus_di + minus_di
    dx = np.where(total > 0, 100 * np.abs(plus_di - minus_di) / np.where(total > 0, total, 1), 0.0)
    dx[np.isnan(plus_di)] = np.nan
    return pd.Series(_wilder(dx, days, skip_nan=True), index=close.index)


def swing_points(prices: np.ndarray, side: int, highs: bool) -> np.ndarray:
    """Indexes of candles strictly beyond each of the `side` candles before and after them.

    A swing at i is known only after candle i + side has closed.
    """
    found = []
    for i in range(side, len(prices) - side):
        around = np.r_[prices[i - side : i], prices[i + 1 : i + side + 1]]
        if (prices[i] > around).all() if highs else (prices[i] < around).all():
            found.append(i)
    return np.array(found, dtype=int)


def weekly_uptrend(dates: pd.Series, close: pd.Series, weeks: int) -> pd.Series:
    """For each day: the last completed week closed above a rising `weeks`-week average.

    A week is complete on its Friday close; on other days the previous week is the last complete one.
    Missing history gives False.
    """
    frame = pd.DataFrame({"date": pd.to_datetime(dates).to_numpy(), "close": close.to_numpy()})
    week_end = frame["date"].dt.to_period("W-FRI")
    weekly = frame.groupby(week_end)["close"].last()
    average = weekly.rolling(weeks, min_periods=weeks).mean()
    good = (weekly > average) & (average > average.shift(1))
    out = []
    for day, period in zip(frame["date"], week_end):
        last_complete = period if day.weekday() == 4 else period - 1
        out.append(bool(good.get(last_complete, False)))
    return pd.Series(out, index=close.index)


def _true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> np.ndarray:
    h, lo, c = high.to_numpy(dtype=float), low.to_numpy(dtype=float), close.to_numpy(dtype=float)
    prev = np.r_[np.nan, c[:-1]]
    tr = np.nanmax(np.vstack([h - lo, np.abs(h - prev), np.abs(lo - prev)]), axis=0)
    return tr


def _wilder(values: np.ndarray, days: int, skip_first: bool = False, skip_nan: bool = False) -> np.ndarray:
    """Wilder smoothing: seed with the mean of the first `days` values, then (prev × (days − 1) + x) ÷ days."""
    x = np.asarray(values, dtype=float)
    out = np.full(len(x), np.nan)
    start = 1 if skip_first else 0
    if skip_nan:
        valid = np.flatnonzero(~np.isnan(x))
        if len(valid) == 0:
            return out
        start = valid[0]
    if len(x) - start < days:
        return out
    seed_end = start + days
    out[seed_end - 1] = x[start:seed_end].mean()
    for i in range(seed_end, len(x)):
        out[i] = (out[i - 1] * (days - 1) + x[i]) / days
    return out
