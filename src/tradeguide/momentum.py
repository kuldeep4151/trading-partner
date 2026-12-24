"""Monthly momentum on the Nifty 50 (docs/momentum-proposal.md).

On the last trading day of each month, using closes up to that day:

- score each member: the return from 12 months ago to 1 month ago (variant C
  divides it by the volatility of daily returns over the same span);
- sell a holding that has left the index or ranks below the exit rank;
- fill the free slots with the best-ranked members not already held.

Variant B also sells everything and waits in cash while the Nifty 50 closes
below its 200-day average. Variants D, E and F (docs/research-proposal.md):

- D scales the money in shares so the chosen 10 would have had a set yearly
  volatility over the past 126 days (Barroso and Santa-Clara, 2015), long only;
- E ranks by nearness to the 52-week high (George and Hwang, 2004);
- F holds a share only while its own 12-to-1-month return is above zero.

Trades happen at the next day's open; that part lives in the backtest and,
later, the live code. Nothing here places orders.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .settings import MomentumSettings

PLAIN, FILTERED, STEADY = "A", "B", "C"
MANAGED, HIGH, ABSOLUTE = "D", "E", "F"
VARIANTS = {
    PLAIN: "A. Plain momentum",
    FILTERED: "B. With the Nifty 50 200-day filter",
    STEADY: "C. Return divided by volatility",
    MANAGED: "D. Volatility-managed (C's ranking, 12% target)",
    HIGH: "E. Nearness to the 52-week high",
    ABSOLUTE: "F. Relative plus absolute momentum",
}
# Which score each variant ranks by.
SCORE_OF = {PLAIN: "return", FILTERED: "return", STEADY: "steady", MANAGED: "steady", HIGH: "high", ABSOLUTE: "return"}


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


def high_score(closes: np.ndarray, t: int, s: MomentumSettings) -> float:
    """The close on day t divided by the highest close of the `high_days` days ending on t."""
    first = t - s.high_days + 1
    if first < 0:
        return math.nan
    span = closes[first : t + 1]
    if np.isnan(span).any() or span.max() <= 0:
        return math.nan
    return float(span[-1] / span.max())


def scores(closes: pd.DataFrame, t: int, members, s: MomentumSettings, kind: str) -> dict[str, float]:
    """Each member's score on day t by `kind` ("return", "steady" or "high"); members without one are left out."""
    out = {}
    for symbol in sorted(members):
        if symbol not in closes.columns:
            continue
        values = closes[symbol].to_numpy(dtype=float)
        value = high_score(values, t, s) if kind == "high" else score(values, t, s, steady=(kind == "steady"))
        if not math.isnan(value):
            out[symbol] = value
    return out


def ranking(
    closes: pd.DataFrame,
    t: int,
    members: frozenset[str] | set[str],
    s: MomentumSettings,
    steady: bool = False,
    kind: str | None = None,
    positive_only: bool = False,
) -> list[str]:
    """Members that can be scored on day t, best first. Ties break by symbol.

    With `positive_only`, a share whose score is not above zero is left out (variant F).
    """
    found = scores(closes, t, members, s, kind or ("steady" if steady else "return"))
    return [sym for value, sym in sorted((-v, k) for k, v in found.items()) if not positive_only or -value > 0]


def invested_share(closes: pd.DataFrame, t: int, symbols, s: MomentumSettings) -> float:
    """Variant D: the fraction of the portfolio to hold in shares on day t.

    The yearly volatility of the chosen shares' equal-weight daily returns over the
    past `vol_days` days, scaled to `vol_target_pct` and capped at `max_invested_pct`.
    Shares without the full history are left out; with none left, the cap is used.
    """
    cap = s.max_invested_pct / 100
    first = t - s.vol_days
    if first < 0:
        return cap
    cols = [sym for sym in symbols if sym in closes.columns]
    window = closes[cols].iloc[first : t + 1]
    window = window.loc[:, window.notna().all()]
    if window.shape[1] == 0:
        return cap
    daily = (window.iloc[1:].to_numpy() / window.iloc[:-1].to_numpy() - 1).mean(axis=1)
    vol = float(np.std(daily, ddof=1) * math.sqrt(252))
    return cap if vol <= 0 else min(cap, s.vol_target_pct / 100 / vol)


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
