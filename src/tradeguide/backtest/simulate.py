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


def simulate_signal(signal: Signal, candles: pd.DataFrame, t: int, settings: Settings) -> Outcome:
    """What happens to the signal made on candle t, using only candles after it."""
    opens = candles["open"].to_numpy(dtype=float)
    highs = candles["high"].to_numpy(dtype=float)
    lows = candles["low"].to_numpy(dtype=float)
    closes = candles["close"].to_numpy(dtype=float)
    dates = candles["date"]
    last = len(candles) - 1

    entry = None
    for day_number in range(1, settings.entry.valid_days + 1):
        i = t + day_number
        if i > last:
            return Outcome(signal, Status.UNFINISHED)
        decision = entry_for_day(signal, day_number, opens[i], highs[i], lows[i], settings)
        if decision.status == EntryStatus.CANCELLED:
            return Outcome(signal, Status.CANCELLED)
        if decision.status == EntryStatus.BUY:
            entry = (i, decision.price)
            break
    if entry is None:
        return Outcome(signal, Status.EXPIRED)

    i, price = entry
    tick, costs, stop = signal.tick_size, settings.costs, signal.stop
    paid = buy_fill(price, costs, tick)
    target = target_price(paid, stop, settings.exit.target_risk_multiple, tick)

    for j in range(i, i + settings.exit.max_holding_days + 1):
        if j > last:
            return Outcome(signal, Status.UNFINISHED)
        exit_ = None
        if j > i and opens[j] <= stop:
            exit_ = (opens[j], ExitReason.STOP_GAP)
        elif j > i and opens[j] >= target:
            exit_ = (opens[j], ExitReason.TARGET_GAP)
        elif lows[j] <= stop:
            exit_ = (stop, ExitReason.STOP)
        elif highs[j] >= target:
            exit_ = (target, ExitReason.TARGET)
        elif j == i + settings.exit.max_holding_days:
            exit_ = (closes[j], ExitReason.TIME)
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
