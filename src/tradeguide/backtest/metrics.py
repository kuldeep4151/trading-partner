"""Summary figures for a list of trades and for holding the Nifty 50 index."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date

import pandas as pd

from .simulate import Trade


@dataclass(frozen=True)
class Summary:
    trades: int
    wins: int
    gross: float
    charges: float
    net: float
    max_drawdown: float  # biggest fall from a peak in cumulative net profit, in rupees
    longest_losing_streak: int
    profit_factor: float | None  # money won / money lost; None with no losing trades
    average_r: float
    exits: dict[str, int]

    @property
    def win_rate(self) -> float:
        return self.wins / self.trades if self.trades else 0.0

    @property
    def average_net(self) -> float:
        return self.net / self.trades if self.trades else 0.0


def in_exit_order(trades: list[Trade]) -> list[Trade]:
    return sorted(trades, key=lambda t: (t.exit_date, t.entry_date, t.symbol, t.pattern))


def summarize(trades: list[Trade]) -> Summary:
    ordered = in_exit_order(trades)
    equity = peak = drawdown = 0.0
    streak = longest = 0
    for t in ordered:
        equity += t.net_pnl
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
        streak = streak + 1 if t.net_pnl < 0 else 0
        longest = max(longest, streak)
    won = sum(t.net_pnl for t in ordered if t.net_pnl > 0)
    lost = -sum(t.net_pnl for t in ordered if t.net_pnl < 0)
    return Summary(
        trades=len(ordered),
        wins=sum(1 for t in ordered if t.net_pnl > 0),
        gross=round(sum(t.gross_pnl for t in ordered), 2),
        charges=round(sum(t.charges.total for t in ordered), 2),
        net=round(sum(t.net_pnl for t in ordered), 2),
        max_drawdown=round(drawdown, 2),
        longest_losing_streak=longest,
        profit_factor=round(won / lost, 2) if lost else None,
        average_r=round(sum(t.r_multiple for t in ordered) / len(ordered), 3) if ordered else 0.0,
        exits=dict(sorted(Counter(str(t.exit_reason) for t in ordered).items())),
    )


def by_year(trades: list[Trade]) -> dict[int, tuple[int, float]]:
    """Trades and net profit by the year each trade was sold."""
    years: dict[int, tuple[int, float]] = {}
    for t in in_exit_order(trades):
        count, net = years.get(t.exit_date.year, (0, 0.0))
        years[t.exit_date.year] = (count + 1, round(net + t.net_pnl, 2))
    return years


@dataclass(frozen=True)
class IndexHold:
    first_day: date
    last_day: date
    bought_at: float
    final_close: float
    max_drawdown_pct: float
    yearly_change_pct: dict[int, float]

    @property
    def return_pct(self) -> float:
        return (self.final_close / self.bought_at - 1) * 100


def index_hold(index: pd.DataFrame, start: date, end: date | None) -> IndexHold | None:
    """Buy the index at the first open on or after start, hold to the last close before end."""
    rows = index[(index["date"] >= pd.Timestamp(start)) & ((index["date"] < pd.Timestamp(end)) if end else True)]
    if len(rows) < 2:
        return None
    closes = rows["close"].to_numpy(dtype=float)
    peaks = pd.Series(closes).cummax().to_numpy()
    bought_at = float(rows["open"].iloc[0])
    yearly = {}
    previous = bought_at
    for year, group in rows.groupby(rows["date"].dt.year):
        last_close = float(group["close"].iloc[-1])
        yearly[int(year)] = round((last_close / previous - 1) * 100, 1)
        previous = last_close
    return IndexHold(
        first_day=rows["date"].iloc[0].date(),
        last_day=rows["date"].iloc[-1].date(),
        bought_at=bought_at,
        final_close=float(closes[-1]),
        max_drawdown_pct=round(float(((peaks - closes) / peaks).max() * 100), 1),
        yearly_change_pct=yearly,
    )
