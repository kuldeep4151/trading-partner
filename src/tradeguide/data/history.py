"""Download history into the store, and read it back checked and adjusted."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Callable, Iterable

import pandas as pd

from ..candles import CandleError, validate
from .adjust import Adjustment, adjust_candles
from .instruments import NIFTY_50_INDEX, Instrument
from .smartapi import SmartApi, SmartApiError
from .store import Store

INDIA = timezone(timedelta(hours=5, minutes=30))
# The day's candle is treated as complete from this time, India time. NSE closes at 15:30.
CANDLE_COMPLETE_AT = time(16, 0)
# A high below the body or a low above it by no more than this fraction of the
# price is a rounding slip in the data and is moved to the body.
REPAIR_TOLERANCE = 0.001


@dataclass(frozen=True)
class Series:
    symbol: str
    candles: pd.DataFrame  # checked and adjusted
    tick_size: float
    adjustments: tuple[Adjustment, ...]
    repaired: tuple[date, ...] = ()  # days whose high or low was moved to the body


@dataclass(frozen=True)
class Problem:
    symbol: str
    reason: str


def last_completed_day(now: datetime) -> date:
    local = now.astimezone(INDIA)
    return local.date() if local.time() >= CANDLE_COMPLETE_AT else local.date() - timedelta(days=1)


def ranges_to_fetch(store: Store, symbol: str, start: date, end: date, table: str = "fetched") -> list[tuple[date, date]]:
    """The parts of start..end not asked for before."""
    done = store.fetched_range(symbol, table)
    if done is None:
        return [(start, end)] if start <= end else []
    todo = []
    if start < done[0]:
        todo.append((start, done[0] - timedelta(days=1)))
    if done[1] < end:
        todo.append((done[1] + timedelta(days=1), end))
    return todo


def fetch_history(
    api: SmartApi,
    store: Store,
    instruments: Iterable[Instrument],
    start: date,
    end: date,
    progress: Callable[[str], None] = print,
) -> list[Problem]:
    """Download the missing daily candles for each instrument up to `end`, the last completed day."""
    problems = []
    for inst in instruments:
        todo = ranges_to_fetch(store, inst.symbol, start, end)
        if not todo:
            progress(f"{inst.symbol}: up to date")
            continue
        try:
            got = 0
            for first, last in todo:
                candles = [c for c in api.daily_candles(inst.exchange, inst.token, first, last) if c.date <= end]
                got += store.save_candles(inst.symbol, candles)
            done = store.fetched_range(inst.symbol)
            store.record_fetch(inst.symbol, min(start, done[0]) if done else start, max(end, done[1]) if done else end)
            progress(f"{inst.symbol}: {got} candles")
        except SmartApiError as error:
            problems.append(Problem(inst.symbol, str(error)))
            progress(f"{inst.symbol}: FAILED, {error}")
    return problems


def fetch_intraday(
    api: SmartApi,
    store: Store,
    instruments: Iterable[Instrument],
    start: date,
    end: date,
    progress: Callable[[str], None] = print,
) -> list[Problem]:
    """Download missing 15-minute candles for each instrument, start to end."""
    problems = []
    for inst in instruments:
        todo = ranges_to_fetch(store, inst.symbol, start, end, "fetched_15m")
        if not todo:
            progress(f"{inst.symbol}: up to date")
            continue
        try:
            got = 0
            for first, last in todo:
                candles = [c for c in api.fifteen_minute_candles(inst.exchange, inst.token, first, last) if c.time.date() <= end]
                got += store.save_intraday(inst.symbol, candles)
            done = store.fetched_range(inst.symbol, "fetched_15m")
            store.record_fetch(
                inst.symbol,
                min(start, done[0]) if done else start,
                max(end, done[1]) if done else end,
                "fetched_15m",
            )
            progress(f"{inst.symbol}: {got} fifteen-minute candles")
        except SmartApiError as error:
            problems.append(Problem(inst.symbol, str(error)))
            progress(f"{inst.symbol}: FAILED, {error}")
    return problems


def load_history(
    store: Store, symbols: Iterable[str], actions: list[Adjustment]
) -> tuple[dict[str, Series], list[Problem]]:
    """Checked, adjusted candles for each symbol. Shares with a problem are left out and listed."""
    instruments = store.instruments()
    series: dict[str, Series] = {}
    problems = []
    for symbol in sorted(symbols):
        inst = instruments.get(symbol)
        raw = store.candles(symbol)
        if inst is None or raw.empty:
            problems.append(Problem(symbol, "no stored candles; run python -m tradeguide.data fetch"))
            continue
        raw, repaired = repair_slips(raw)
        adjusted, applied, unexplained = adjust_candles(symbol, raw, actions)
        if unexplained:
            gaps = ", ".join(f"{u.date} ({u.gap_pct:+.0f}%)" for u in unexplained)
            problems.append(
                Problem(symbol, f"price gaps nothing explains on {gaps}; add them to config/corporate_actions.csv")
            )
            continue
        try:
            candles = validate(adjusted)
        except CandleError as error:
            problems.append(Problem(symbol, f"bad candle data: {error}"))
            continue
        series[symbol] = Series(symbol, candles, inst.tick_size, tuple(applied), repaired)
    return series, problems


def repair_slips(candles: pd.DataFrame) -> tuple[pd.DataFrame, tuple[date, ...]]:
    """Move a high just below the body, or a low just above it, onto the body.

    Seen in Angel One's adjusted history, for example SBILIFE on 2023-03-03: open
    1100.15, low 1100.20. Bigger mismatches are left for validate() to reject.
    """
    top = candles[["open", "close"]].max(axis=1)
    bottom = candles[["open", "close"]].min(axis=1)
    slack = top * REPAIR_TOLERANCE
    high_slip = (candles["high"] < top) & (top - candles["high"] <= slack)
    low_slip = (candles["low"] > bottom) & (candles["low"] - bottom <= slack)
    if not (high_slip.any() or low_slip.any()):
        return candles, ()
    fixed = candles.copy()
    fixed.loc[high_slip, "high"] = top[high_slip]
    fixed.loc[low_slip, "low"] = bottom[low_slip]
    return fixed, tuple(d.date() for d in candles.loc[high_slip | low_slip, "date"])


def load_index(store: Store) -> pd.DataFrame | None:
    raw = store.candles(NIFTY_50_INDEX.symbol)
    if raw.empty:
        return None
    try:
        return validate(raw)
    except CandleError:
        return None
