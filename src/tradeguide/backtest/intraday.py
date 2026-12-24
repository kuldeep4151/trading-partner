"""Entry timing on 15-minute candles (spec step 6; readings 21 in docs/decisions.md).

Only completed candles are used. After a 15-minute candle closes above the
trigger, the buy is at the next 15-minute open, if that price is above the
trigger and no more than the highest allowed buy price, above the day's VWAP
so far and above the top of the CPR, and the latest confirmed 1-hour swing low
is unbroken. A candle that fails leaves later ones free to pass until the
trigger's 3 days run out. Reaching the stop first cancels the signal.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, time, timedelta

import pandas as pd

from ..indicators import swing_points
from ..patterns import Signal
from ..settings import Settings

# Angel One adjusts daily and 15-minute history differently for corporate actions
# (on 2017-06-30 TATASTEEL's 15-minute prices were exactly 10x the daily ones).
# Each day's 15-minute candles are scaled onto the daily candle; if the open, high
# and low disagree on the scale by more than this, the day counts as missing data.
SCALE_TOLERANCE = 0.01

SESSION_OPEN = time(9, 15)
SESSION_CLOSE = time(15, 30)
HISTORY_DAYS = 5  # previous trading days of 1-hour candles kept for the swing-low check


@dataclass(frozen=True)
class IntradayEntry:
    status: str  # "buy", "cancelled", "expired" or "unfinished"
    day: int | None = None  # index of the daily candle of the buy
    price: float | None = None  # the 15-minute open bought at, before slippage
    bars_after: pd.DataFrame | None = None  # that day's 15-minute candles from the buy on
    missing_days: int = 0  # trigger days with no 15-minute data


def align_to_daily(bars: pd.DataFrame, day_open: float, day_high: float, day_low: float) -> pd.DataFrame | None:
    """One day's 15-minute candles rescaled to the daily candle's price basis, or None if they disagree."""
    if bars.empty:
        return None
    ratios = sorted((day_open / bars["open"].iloc[0], day_high / bars["high"].max(), day_low / bars["low"].min()))
    scale = ratios[1]
    if ratios[2] / ratios[0] - 1 > SCALE_TOLERANCE:
        return None
    if abs(scale - 1) < 1e-9:
        return bars
    scaled = bars.copy()
    for col in ("open", "high", "low", "close"):
        scaled[col] = scaled[col] * scale
    scaled["volume"] = scaled["volume"] / scale
    return scaled


def cpr_top(high: float, low: float, close: float) -> float:
    """Top of the central pivot range from the previous day's high, low and close."""
    pivot = (high + low + close) / 3
    bc = (high + low) / 2
    return max(2 * pivot - bc, bc)


def hourly(bars: pd.DataFrame) -> pd.DataFrame:
    """1-hour candles (09:15–10:15, …, 15:15–15:30) from 15-minute candles, with each one's end time."""
    if bars.empty:
        return pd.DataFrame(columns=["end", "low"])
    t = bars["time"]
    minutes = (t.dt.hour * 60 + t.dt.minute) - (SESSION_OPEN.hour * 60 + SESSION_OPEN.minute)
    slot_start = t.dt.normalize() + pd.to_timedelta(SESSION_OPEN.hour * 60 + SESSION_OPEN.minute + (minutes // 60) * 60, unit="m")
    close_time = t.dt.normalize() + pd.to_timedelta(SESSION_CLOSE.hour * 60 + SESSION_CLOSE.minute, unit="m")
    end = pd.concat([slot_start + pd.Timedelta(hours=1), close_time], axis=1).min(axis=1)
    grouped = pd.DataFrame({"end": end, "low": bars["low"]}).groupby("end", sort=True)["low"].min()
    return grouped.reset_index()


def swing_low_unbroken(hour_bars: pd.DataFrame, side: int) -> tuple[bool, str]:
    """The latest confirmed 1-hour swing low, and whether any later 1-hour low went below it."""
    lows = hour_bars["low"].to_numpy(dtype=float)
    swings = swing_points(lows, side, highs=False)
    swings = swings[swings + side <= len(lows) - 1]
    if len(swings) == 0:
        return False, "No confirmed 1-hour swing low yet: missing data."
    i = int(swings[-1])
    if (lows[i + 1 :] < lows[i]).any():
        return False, f"1-hour swing low {lows[i]:.2f} was broken."
    return True, f"1-hour swing low {lows[i]:.2f} unbroken."


def intraday_entry(
    signal: Signal,
    candles: pd.DataFrame,
    t: int,
    bars_by_day: dict[date, pd.DataFrame],
    settings: Settings,
) -> IntradayEntry:
    """When, if ever, the signal made on daily candle t is bought, judged on 15-minute candles."""
    dates = candles["date"]
    lows = candles["low"].to_numpy(dtype=float)
    side = settings.situation.hour_swing_side_candles
    missing = 0
    for n in range(1, settings.entry.valid_days + 1):
        i = t + n
        if i >= len(candles):
            return IntradayEntry("unfinished", missing_days=missing)
        day = dates.iloc[i].date()
        bars = bars_by_day.get(day)
        if bars is None or bars.empty:
            missing += 1
            if lows[i] <= signal.stop:  # the daily candle still shows the stop was reached
                return IntradayEntry("cancelled", missing_days=missing)
            continue
        prev = candles.iloc[i - 1]
        top = cpr_top(prev["high"], prev["low"], prev["close"])
        history = pd.concat(
            [bars_by_day[d] for d in (dates.iloc[k].date() for k in range(max(0, i - HISTORY_DAYS), i)) if d in bars_by_day]
            or [bars.iloc[0:0]]
        )
        b_low = bars["low"].to_numpy(dtype=float)
        b_high = bars["high"].to_numpy(dtype=float)
        b_close = bars["close"].to_numpy(dtype=float)
        b_open = bars["open"].to_numpy(dtype=float)
        b_vol = bars["volume"].to_numpy(dtype=float)
        pv = vol = 0.0
        for j in range(len(bars)):
            if b_low[j] <= signal.stop:
                return IntradayEntry("cancelled", missing_days=missing)
            pv += (b_high[j] + b_low[j] + b_close[j]) / 3 * b_vol[j]
            vol += b_vol[j]
            if b_close[j] <= signal.trigger or j + 1 >= len(bars):
                continue
            price = b_open[j + 1]
            if not signal.trigger < price <= signal.max_buy:
                continue
            vwap = pv / vol if vol > 0 else math.nan
            if math.isnan(vwap) or price <= vwap or price <= top:
                continue
            done_by = bars["time"].iloc[j] + timedelta(minutes=15)
            hours = hourly(pd.concat([history, bars.iloc[: j + 1]]))
            hours = hours[hours["end"] <= done_by]
            ok, _ = swing_low_unbroken(hours, side)
            if ok:
                return IntradayEntry("buy", i, float(price), bars.iloc[j + 1 :], missing)
    return IntradayEntry("expired", missing_days=missing)
