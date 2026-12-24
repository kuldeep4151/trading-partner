"""Monthly momentum on the Nifty 50 (docs/momentum-proposal.md).

On the last trading day of each month, using closes up to that day:

- score each member: the return from 12 months ago to 1 month ago (variant C
  divides it by the volatility of daily returns over the same span);
- sell a holding that has left the index or ranks below the exit rank;
- fill the free slots with the best-ranked members not already held.

Variant B also sells everything and waits in cash while the Nifty 50 closes
below its 200-day average. Trades happen at the next day's open; that part
lives in the backtest and, later, the live code. Nothing here places orders.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .settings import MomentumSettings

PLAIN, FILTERED, STEADY = "A", "B", "C"
VARIANTS = {
    PLAIN: "A. Plain momentum",
    FILTERED: "B. With the Nifty 50 200-day filter",
    STEADY: "C. Return divided by volatility",
}


def score(closes: np.ndarray, t: int, s: MomentumSettings, steady: bool = False) -> float:
    """Momentum score on day t from one share's closes, or nan if there is not enough history.

    Return from the close `lookback_days` back to the close `skip_days` back, so the
    latest month is skipped. With `steady`, divided by the standard deviation of daily
    returns over that same span.
    """
    first, last = t - s.lookback_days, t - s.skip_days
    if first < 0:
        return math.nan
    span = closes[first : last + 1]
    if len(span) < 2 or np.isnan(span).any() or span[0] <= 0:
        return math.nan
    ret = span[-1] / span[0] - 1
    if not steady:
        return float(ret)
    daily = span[1:] / span[:-1] - 1
    vol = float(np.std(daily, ddof=1))
    return float(ret / vol) if vol > 0 else math.nan


def ranking(closes: pd.DataFrame, t: int, members: frozenset[str] | set[str], s: MomentumSettings, steady: bool) -> list[str]:
    """Members that can be scored on day t, best first. Ties break by symbol."""
    scored = []
    for symbol in sorted(members):
        if symbol not in closes.columns:
            continue
        value = score(closes[symbol].to_numpy(dtype=float), t, s, steady)
        if not math.isnan(value):
            scored.append((-value, symbol))
    return [symbol for _, symbol in sorted(scored)]


@dataclass(frozen=True)
class Rebalance:
    sells: tuple[str, ...]
    buys: tuple[str, ...]
    reasons: dict[str, str]


def rebalance(held: set[str], ranked: list[str], members: frozenset[str] | set[str], s: MomentumSettings) -> Rebalance:
    """Which holdings to sell and which shares to buy at the next open."""
    position = {symbol: k + 1 for k, symbol in enumerate(ranked)}
    reasons = {}
    sells = []
    for symbol in sorted(held):
        if symbol not in members:
            sells.append(symbol)
            reasons[symbol] = "left the index"
        elif symbol not in position:
            sells.append(symbol)
            reasons[symbol] = "could not be ranked (missing prices)"
        elif position[symbol] > s.exit_rank:
            sells.append(symbol)
            reasons[symbol] = f"ranked {position[symbol]}, below {s.exit_rank}"
    kept = held - set(sells)
    free = s.holdings - len(kept)
    buys = [symbol for symbol in ranked[: s.holdings] if symbol not in kept][: max(0, free)]
    for symbol in buys:
        reasons[symbol] = f"ranked {position[symbol]}"
    return Rebalance(tuple(sells), tuple(buys), reasons)


def market_ok(index_closes: np.ndarray, t: int, days: int) -> bool | None:
    """True if the index closed above its `days`-day average on day t; None without enough history."""
    if t + 1 < days:
        return None
    return bool(index_closes[t] > index_closes[t - days + 1 : t + 1].mean())
