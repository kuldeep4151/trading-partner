"""Follow one signal through daily candles: entry, then exit.

Entry uses the engine's entry_for_day, the same rules as live. Exit rules (build
spec and docs/decisions.md):

- From the day after entry, a day that opens at or below the stop sells at the
  open, and one that opens at or above the target sells at the open.
- A day that reaches the stop sells at the stop. If it also reaches the
  target, the order is unknown and the stop is counted.
- A day that reaches the target sells at the target.
- Otherwise the trade is sold at the close of the 10th trading day after entry.

Every buy and sell is 0.1% worse than these prices (slippage), and the target
is 2× the risk from the actual buy price.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import numpy as np
import pandas as pd

from ..engine import EntryStatus, entry_for_day
from ..patterns import Signal
from ..risk import target_price
from ..settings import Settings
from .costs import Charges, buy_fill, round_trip_charges, sell_fill


class Status(StrEnum):
    TRADED = "traded"
    EXPIRED = "expired"  # price never went above the trigger in time
    CANCELLED = "cancelled"  # hammer: stop reached before the trigger
    UNFINISHED = "unfinished"  # the data ends before the trade does


class ExitReason(StrEnum):
    STOP = "stop"
    STOP_GAP = "stop, opened below it"
    TARGET = "target"
    TARGET_GAP = "target, opened above it"
    TIME = "time limit"
    SWING = "close below last higher swing low"


@dataclass(frozen=True)
class Trade:
    symbol: str
    pattern: str
    signal_date: pd.Timestamp
    entry_date: pd.Timestamp
    exit_date: pd.Timestamp
    quantity: int
    entry_price: float  # paid, after slippage
    exit_price: float  # received, after slippage
    stop: float
    target: float
    exit_reason: ExitReason
    planned_loss: float  # loss at the stop if bought at the highest allowed price, known before buying
    charges: Charges

    @property
    def buy_value(self) -> float:
        return self.quantity * self.entry_price

    @property
    def risk_at_entry(self) -> float:
        return max(0.0, self.quantity * (self.entry_price - self.stop))

    @property
    def gross_pnl(self) -> float:
        return round(self.quantity * (self.exit_price - self.entry_price), 2)

    @property
    def net_pnl(self) -> float:
        return round(self.gross_pnl - self.charges.total, 2)

    @property
    def r_multiple(self) -> float:
        return self.net_pnl / self.risk_at_entry if self.risk_at_entry else 0.0


@dataclass(frozen=True)
class Outcome:
    signal: Signal
    status: Status
    trade: Trade | None = None


def simulate_signal(
    signal: Signal,
    candles: pd.DataFrame,
    t: int,
    settings: Settings,
    swing_lows: np.ndarray | None = None,
) -> Outcome:
    """What happens to the signal made on candle t, using only candles after it.

    With `swing_lows` (indexes of confirmed-later swing lows), the extra exit is
    also used: sell at the next open after a close below the last higher swing low.
    """
    opens = candles["open"].to_numpy(dtype=float)
    highs = candles["high"].to_numpy(dtype=float)
    lows = candles["low"].to_numpy(dtype=float)
    last = len(candles) - 1

    for day_number in range(1, settings.entry.valid_days + 1):
        i = t + day_number
        if i > last:
            return Outcome(signal, Status.UNFINISHED)
        decision = entry_for_day(signal, day_number, opens[i], highs[i], lows[i], settings)
        if decision.status == EntryStatus.CANCELLED:
            return Outcome(signal, Status.CANCELLED)
        if decision.status == EntryStatus.BUY:
            return follow_exit(signal, candles, i, decision.price, settings, swing_lows=swing_lows)
    return Outcome(signal, Status.EXPIRED)


def follow_exit(
    signal: Signal,
    candles: pd.DataFrame,
    i: int,
    price: float,
    settings: Settings,
    entry_bars: pd.DataFrame | None = None,
    swing_lows: np.ndarray | None = None,
) -> Outcome:
    """The trade bought at `price` on candle i, followed to its exit.

    `entry_bars`, when given, are the 15-minute candles of day i from the buy
    on; the stop and target are checked on them instead of the daily candle.
    """
    opens = candles["open"].to_numpy(dtype=float)
    highs = candles["high"].to_numpy(dtype=float)
    lows = candles["low"].to_numpy(dtype=float)
    closes = candles["close"].to_numpy(dtype=float)
    dates = candles["date"]
    last = len(candles) - 1
    tick, costs, stop = signal.tick_size, settings.costs, signal.stop
    paid = buy_fill(price, costs, tick)
    target = target_price(paid, stop, settings.exit.target_risk_multiple, tick)
    swing_exit_pending = False

    for j in range(i, i + settings.exit.max_holding_days + 1):
        if j > last:
            return Outcome(signal, Status.UNFINISHED)
        if j == i and entry_bars is not None:
            day_low, day_high = float(entry_bars["low"].min()), float(entry_bars["high"].max())
            exit_ = _intraday_exit(entry_bars, stop, target)
        else:
            day_low, day_high = lows[j], highs[j]
            exit_ = None
            if j > i and opens[j] <= stop:
                exit_ = (opens[j], ExitReason.STOP_GAP)
            elif j > i and swing_exit_pending:
                exit_ = (opens[j], ExitReason.SWING)
            elif j > i and opens[j] >= target:
                exit_ = (opens[j], ExitReason.TARGET_GAP)
            elif day_low <= stop:
                exit_ = (stop, ExitReason.STOP)
            elif day_high >= target:
                exit_ = (target, ExitReason.TARGET)
        if exit_ is None and j == i + settings.exit.max_holding_days:
            exit_ = (closes[j], ExitReason.TIME)
        if exit_ is None and swing_lows is not None and j > i:
            level = last_higher_swing_low(lows, swing_lows, j, settings.situation.swing_side_candles)
            swing_exit_pending = level is not None and closes[j] < level
        if exit_ is not None:
            received = sell_fill(exit_[0], costs, tick)
            q = signal.quantity
            trade = Trade(
                symbol=signal.symbol,
                pattern=signal.pattern,
                signal_date=signal.signal_date,
                entry_date=dates.iloc[i],
                exit_date=dates.iloc[j],
                quantity=q,
                entry_price=paid,
                exit_price=received,
                stop=stop,
                target=target,
                exit_reason=exit_[1],
                planned_loss=signal.planned_loss,
                charges=round_trip_charges(q * paid, q * received, costs),
            )
            return Outcome(signal, Status.TRADED, trade)
    raise AssertionError("unreachable: the time limit always exits")


def last_higher_swing_low(lows: np.ndarray, swing_lows: np.ndarray, j: int, side: int) -> float | None:
    """The most recent swing low known by candle j that is higher than the swing low before it."""
    known = swing_lows[swing_lows + side <= j]
    for a, b in zip(known[::-1][1:], known[::-1]):
        if lows[b] > lows[a]:
            return float(lows[b])
    return None


def _intraday_exit(bars: pd.DataFrame, stop: float, target: float) -> tuple[float, ExitReason] | None:
    """Stop or target on the 15-minute candles after a buy. A candle reaching both counts the stop."""
    for low, high in zip(bars["low"].to_numpy(dtype=float), bars["high"].to_numpy(dtype=float)):
        if low <= stop:
            return stop, ExitReason.STOP
        if high >= target:
            return target, ExitReason.TARGET
    return None
