"""The one rule engine.

The backtest (stage 2) and the live app (stage 4) both call these functions, so
a rule cannot behave one way in testing and another way live. The engine only
produces instructions and prices. It has no code that places, changes or
cancels orders.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import pandas as pd

from .patterns import Signal, breakout_indicators, detect_breakout, detect_hammer
from .risk import round_to_tick, rupees, target_price
from .settings import Settings


def scan_day(
    candles: pd.DataFrame,
    settings: Settings,
    symbol: str,
    t: int | None = None,
    tick_size: float | None = None,
    indicators: pd.DataFrame | None = None,
) -> list[Signal]:
    """Every enabled pattern found on day t (default: the last completed candle).

    Only candles up to and including day t reach the detectors, so a result can
    never depend on what happened later. Signals that failed a check are kept so
    the screens can show near misses; act only on those whose `ok` is true.
    """
    if t is None:
        t = len(candles) - 1
    if t < settings.levels.lookback_days:
        return []
    visible = candles.iloc[: t + 1]
    if indicators is not None:
        indicators = indicators.iloc[: t + 1]
    tick = tick_size or settings.data.default_tick_size
    found = []
    if settings.breakout.enabled:
        found.append(detect_breakout(visible, t, settings, symbol, tick, indicators))
    if settings.hammer.enabled:
        found.append(detect_hammer(visible, t, settings, symbol, tick))
    return [signal for signal in found if signal is not None]


def scan_history(
    candles: pd.DataFrame,
    settings: Settings,
    symbol: str,
    tick_size: float | None = None,
) -> list[Signal]:
    """scan_day for every day with enough history, oldest first. Used by the backtest."""
    indicators = breakout_indicators(candles, settings.breakout)
    signals = []
    for t in range(settings.levels.lookback_days, len(candles)):
        signals.extend(scan_day(candles, settings, symbol, t, tick_size, indicators))
    return signals


class EntryStatus(StrEnum):
    WAIT = "wait"  # price has not gone above the trigger
    BUY = "buy"
    SKIP_DAY = "skip_day"  # the first price above the trigger was too high; the trigger stays valid
    CANCELLED = "cancelled"  # price hit the stop before the trigger
    EXPIRED = "expired"  # the trigger's valid days are over


@dataclass(frozen=True)
class EntryDecision:
    status: EntryStatus
    reason: str
    price: float | None = None  # buy price: the backtest fill, or the live price seen
    target: float | None = None  # from that price, at the target risk multiple


def entry_for_day(
    signal: Signal,
    day_number: int,
    open_: float,
    high: float,
    low: float,
    settings: Settings,
) -> EntryDecision:
    """Backtest entry on one daily candle, day_number trading days after the signal.

    - Opens above the trigger by no more than the allowed amount: buy at the open.
    - Opens further above it: skip that day. The trigger stays valid.
    - Goes above the trigger during the day: buy at the first price above it,
      the trigger plus one tick.
    - Patterns that cancel when the stop is hit first (the hammer): cancel if the
      day opens at or below the stop, or falls to it without reaching the
      trigger. When one day reaches both and the order is unknown, assume the
      worse case: it is bought, and the backtest applies the stop that same day.
    """
    if day_number > settings.entry.valid_days:
        return _expired(signal, settings)
    if day_number < 1:
        raise ValueError("day_number counts trading days after the signal day, starting at 1")
    if signal.cancel_if_stop_hit_first and open_ <= signal.stop:
        return EntryDecision(
            EntryStatus.CANCELLED,
            f"Opened at {rupees(open_)}, at or below the stop {rupees(signal.stop)}, before reaching the trigger.",
        )
    if open_ > signal.trigger:
        return _buy_or_skip(signal, open_, settings, f"Opened at {rupees(open_)}")
    if high > signal.trigger:
        first_above = round_to_tick(signal.trigger + signal.tick_size, signal.tick_size)
        return _buy_or_skip(signal, first_above, settings, f"Went above the trigger; first price above it is {rupees(first_above)}")
    if signal.cancel_if_stop_hit_first and low <= signal.stop:
        return EntryDecision(
            EntryStatus.CANCELLED,
            f"Fell to {rupees(low)}, at or below the stop {rupees(signal.stop)}, before reaching the trigger.",
        )
    return EntryDecision(EntryStatus.WAIT, f"Stayed at or below the trigger {rupees(signal.trigger)}.")


def entry_for_price(signal: Signal, day_number: int, price: float, settings: Settings) -> EntryDecision:
    """Live entry check for one price, with the same rules as entry_for_day.

    The first price above the trigger each day decides. After SKIP_DAY the caller
    ignores the signal until the next trading day, as the backtest does.
    """
    if day_number > settings.entry.valid_days:
        return _expired(signal, settings)
    if day_number < 1:
        raise ValueError("day_number counts trading days after the signal day, starting at 1")
    if signal.cancel_if_stop_hit_first and price <= signal.stop:
        return EntryDecision(
            EntryStatus.CANCELLED,
            f"Price {rupees(price)} is at or below the stop {rupees(signal.stop)} before reaching the trigger.",
        )
    if price > signal.trigger:
        return _buy_or_skip(signal, price, settings, f"Price is {rupees(price)}")
    return EntryDecision(EntryStatus.WAIT, f"Price {rupees(price)} is not above the trigger {rupees(signal.trigger)}.")


def _buy_or_skip(signal: Signal, price: float, settings: Settings, how: str) -> EntryDecision:
    if price <= signal.max_buy:
        target = target_price(price, signal.stop, settings.exit.target_risk_multiple, signal.tick_size)
        return EntryDecision(
            EntryStatus.BUY,
            f"{how}, above the trigger {rupees(signal.trigger)} and within the highest buy price {rupees(signal.max_buy)}.",
            price,
            target,
        )
    return EntryDecision(
        EntryStatus.SKIP_DAY,
        f"{how}, more than {settings.entry.max_above_trigger_pct:g}% above the trigger {rupees(signal.trigger)}. "
        "Don't chase it today.",
    )


def _expired(signal: Signal, settings: Settings) -> EntryDecision:
    return EntryDecision(
        EntryStatus.EXPIRED,
        f"Price did not go above {rupees(signal.trigger)} within {settings.entry.valid_days} trading days.",
    )
