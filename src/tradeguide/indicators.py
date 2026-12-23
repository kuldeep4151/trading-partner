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
