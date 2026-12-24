"""Where prices and holdings come from, and when data counts as stale.

Stage 3 has no live feed: the real screens use `NoFeed`, and the sample session
uses `ManualPrices`, which the sample controls move. Stage 4 adds the Angel One
feed behind the same `latest()` call.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Callable, Protocol

from ..data.history import INDIA

MARKET_OPEN = time(9, 15)
MARKET_CLOSE = time(15, 30)
STALE_AFTER = timedelta(seconds=60)  # spec: no update for 60 seconds in market hours


def india_now() -> datetime:
    return datetime.now(INDIA)


def market_open(now: datetime) -> bool:
    """NSE hours on a weekday, India time. Exchange holidays are not known yet (stage 4)."""
    local = now.astimezone(INDIA)
    return local.weekday() < 5 and MARKET_OPEN <= local.time() <= MARKET_CLOSE


@dataclass(frozen=True)
class Quote:
    price: float
    at: datetime


class PriceSource(Protocol):
    def latest(self, symbol: str) -> Quote | None: ...


class NoFeed:
    """No live prices yet."""

    def latest(self, symbol: str) -> Quote | None:
        return None


class ManualPrices:
    """Prices set by hand: the sample controls and the tests. Stopping it freezes every quote's time."""

    def __init__(self, clock: Callable[[], datetime] = india_now):
        self.clock = clock
        self.quotes: dict[str, Quote] = {}
        self.stopped = False

    def set(self, symbol: str, price: float) -> None:
        if not self.stopped:
            self.quotes[symbol] = Quote(price, self.clock())

    def stop(self) -> None:
        self.stopped = True

    def resume(self) -> None:
        self.stopped = False
        now = self.clock()
        self.quotes = {s: Quote(q.price, now) for s, q in self.quotes.items()}

    def latest(self, symbol: str) -> Quote | None:
        return self.quotes.get(symbol)


def stale_seconds(quotes: list[Quote | None], now: datetime) -> float | None:
    """Seconds since the oldest quote was updated, or None if there are no quotes at all."""
    present = [q for q in quotes if q is not None]
    if not present or len(present) < len(quotes):
        return None
    return (now - min(q.at for q in present)).total_seconds()


class BrokerHoldings(Protocol):
    def holdings(self) -> dict[str, int] | None:
        """Shares held in Angel One per symbol, or None when they cannot be read."""
        ...


class NoBrokerHoldings:
    """Stage 4 reads holdings from the Angel One API."""

    def holdings(self) -> dict[str, int] | None:
        return None


class ManualHoldings:
    def __init__(self, holdings: dict[str, int] | None = None):
        self.value = holdings

    def holdings(self) -> dict[str, int] | None:
        return self.value
