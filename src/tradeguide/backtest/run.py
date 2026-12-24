"""Run the backtest for one period and judge each rule.

The development run cuts every share's candles at the holdout start, so no
candle from the untouched period is ever read. The final run reads all
candles (earlier ones are needed for levels and indicators) but counts only
signals from the holdout start on.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import Callable

import pandas as pd

from ..data.history import Series
from ..engine import scan_history
from ..patterns import BREAKOUT, HAMMER, Signal
from ..revision import effective
from ..risk import rupees
from ..settings import Settings
from .metrics import IndexHold, Summary, index_hold, summarize
from .portfolio import PortfolioResult, run_portfolio
from .simulate import Outcome, simulate_signal

RULES = {BREAKOUT: {BREAKOUT}, HAMMER: {HAMMER}, "both": {BREAKOUT, HAMMER}}


@dataclass(frozen=True)
class RuleResult:
    name: str
    outcomes: tuple[Outcome, ...]
    portfolio: PortfolioResult
    summary: Summary

    @property
    def statuses(self) -> Counter:
        return Counter(str(o.status) for o in self.outcomes)


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class BacktestResult:
    label: str
    start: date
    end: date | None  # first day NOT included; None = to the end of the data
    data_through: date | None
    shares: tuple[str, ...]
    rules: dict[str, RuleResult]
    index: IndexHold | None
    fingerprint: str
    final: bool


def run_backtest(
    series: dict[str, Series],
    settings: Settings,
    start: date,
    end: date | None,
    index_candles: pd.DataFrame | None,
    label: str,
    final: bool = False,
    allow: Callable[[Signal], bool] | None = None,
) -> BacktestResult:
    """`allow`, when given, is an extra filter: signals it rejects are ignored (used by studies)."""
    settings = effective(settings)
    outcomes: list[Outcome] = []
    last_dates = []
    for symbol in sorted(series):
        s = series[symbol]
        candles = s.candles
        if end is not None:
            candles = _as_known_before(candles, s, end)
        if candles.empty:
            continue
        last_dates.append(candles["date"].iloc[-1].date())
        position = {d: i for i, d in enumerate(candles["date"])}
        for signal in scan_history(candles, settings, symbol, s.tick_size):
            if signal.ok and signal.signal_date >= pd.Timestamp(start) and (allow is None or allow(signal)):
                outcomes.append(simulate_signal(signal, candles, position[signal.signal_date], settings))

    rules = {}
    for name, patterns in RULES.items():
        chosen = tuple(o for o in outcomes if o.signal.pattern in patterns)
        portfolio = run_portfolio([o.trade for o in chosen if o.trade is not None], settings.risk)
        rules[name] = RuleResult(name, chosen, portfolio, summarize(list(portfolio.taken)))

    index = index_hold(index_candles, start, end) if index_candles is not None else None
    return BacktestResult(
        label=label,
        start=start,
        end=end,
        data_through=max(last_dates) if last_dates else None,
        shares=tuple(sorted(series)),
        rules=rules,
        index=index,
        fingerprint=fingerprint(series, settings, index_candles, start, end, final),
        final=final,
    )


def _as_known_before(candles: pd.DataFrame, s: Series, end: date) -> pd.DataFrame:
    """Candles before `end`, without adjustments for splits on or after it.

    Undoing those keeps prices as they were traded then and keeps the untouched
    period's corporate actions out of the development run.
    """
    cut = candles[candles["date"] < pd.Timestamp(end)].reset_index(drop=True)
    later = 1.0
    for a in s.adjustments:
        if a.ex_date >= end:
            later *= a.factor
    if later != 1.0:
        cut = cut.copy()
        for col in ("open", "high", "low", "close"):
            cut[col] = cut[col] / later
        cut["volume"] = cut["volume"] * later
    return cut


def pass_checks(
    summary: Summary, peak_capital: float, settings: Settings, index_fall_pct: float | None = None
) -> list[Check]:
    """The build spec's pass test for one rule: enough trades, a profit after costs, an acceptable worst fall.

    The worst fall is measured against the most money the rule had in trades at once. It must be
    no worse than the index fund's worst fall over the same period (`max_drawdown_vs_index`), or
    else within `max_drawdown_pct`.
    """
    b = settings.backtest
    fall_pct = summary.max_drawdown / peak_capital * 100 if peak_capital else 0.0
    if b.max_drawdown_vs_index:
        if index_fall_pct is None:
            fall = Check("Worst fall", False, "No Nifty 50 data to compare the worst fall with.")
        else:
            fall = Check(
                "Worst fall",
                summary.trades > 0 and fall_pct <= index_fall_pct,
                f"{rupees(summary.max_drawdown)}, {fall_pct:.1f}% of the {rupees(peak_capital)} in trades at once "
                f"(needs no worse than the index fund's {index_fall_pct:.1f}%).",
            )
    else:
        limit = peak_capital * b.max_drawdown_pct / 100
        fall = Check(
            "Worst fall",
            summary.trades > 0 and summary.max_drawdown <= limit,
            f"{rupees(summary.max_drawdown)} (needs at most {b.max_drawdown_pct:g}% of the "
            f"{rupees(peak_capital)} in trades at once, {rupees(limit)}).",
        )
    return [
        Check("Trades", summary.trades >= b.min_trades, f"{summary.trades} (needs at least {b.min_trades})."),
        Check("Profit after all costs", summary.net > 0, f"{rupees(summary.net)} (needs above ₹0)."),
        fall,
    ]


def fingerprint(
    series: dict[str, Series],
    settings: Settings,
    index_candles: pd.DataFrame | None,
    start: date,
    end: date | None,
    final: bool,
) -> str:
    """Short hash of everything the result depends on. Same fingerprint, same report."""
    h = hashlib.sha256()
    h.update(repr((settings, start, end, final)).encode())
    for symbol in sorted(series):
        s = series[symbol]
        candles = s.candles if end is None else _as_known_before(s.candles, s, end)
        h.update(repr((symbol, s.tick_size)).encode())
        h.update(candles.to_csv(index=False).encode())
    if index_candles is not None:
        used = index_candles if end is None else index_candles[index_candles["date"] < pd.Timestamp(end)]
        h.update(used.to_csv(index=False).encode())
    return h.hexdigest()[:12]
