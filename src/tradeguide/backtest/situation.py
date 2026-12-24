"""Backtest the situation-based logic on the development period.

    python -m tradeguide.backtest.situation

Main version (recorded in docs/decisions.md before any run): intraday checks
on, standard exits, signals 2016-01-01 to 2022-12-31. Everything else in the
report is a comparison. Results without results and RBI dates are provisional.
"""

from __future__ import annotations

import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date

import pandas as pd

from ..data.adjust import load_actions
from ..data.history import Series, load_history, load_index
from ..data.store import DB_PATH, Store
from ..data.watchlist import load_watchlist
from ..indicators import sma
from ..patterns import BREAKOUT, HAMMER, Signal
from ..risk import rupees
from ..settings import Settings, load_settings
from ..situation import BOUNCE, CHECK_ORDER, PULLBACK, Context, Events, candidates, evaluate, first_failure, load_events
from ..situation import BREAKOUT as SIT_BREAKOUT
from .__main__ import _write
from .intraday import align_to_daily, intraday_entry
from .metrics import summarize
from .portfolio import ALREADY_HELD, DAILY_LIMIT, PAUSED, PortfolioResult, run_portfolio
from .report import SURVIVORSHIP
from .run import BacktestResult, _as_known_before, run_backtest
from .simulate import Outcome, Status, follow_exit, simulate_signal
from .study import IndexFund, index_fund
from .tax import financial_year, tax_by_year, trades_tax

SETUPS = (SIT_BREAKOUT, PULLBACK, BOUNCE)


@dataclass(frozen=True)
class Evaluated:
    signal: Signal
    t: int  # index of the signal day in the share's candles


@dataclass(frozen=True)
class Variant:
    label: str
    start: date
    outcomes: tuple[Outcome, ...]
    portfolio: PortfolioResult
    no_intraday_data: int = 0  # passed signals with no 15-minute data on any trigger day


def evaluate_all(
    series: dict[str, Series], settings: Settings, start: date, end: date, index: pd.DataFrame, events: Events
) -> tuple[dict[str, list[Evaluated]], dict[str, tuple[pd.DataFrame, Context]]]:
    """Every candidate signal from start to before end, with all checks recorded, and the candles used."""
    above = index["close"] > sma(index["close"], settings.situation.market_average_days)
    market = dict(zip(index["date"], above))
    found: dict[str, list[Evaluated]] = {}
    used: dict[str, tuple[pd.DataFrame, Context]] = {}
    for symbol in sorted(series):
        s = series[symbol]
        candles = _as_known_before(s.candles, s, end)
        if len(candles) <= settings.levels.lookback_days:
            continue
        ctx = Context(candles, settings)
        used[symbol] = (candles, ctx)
        rows = []
        for t in range(settings.levels.lookback_days, len(candles)):
            day = candles["date"].iloc[t]
            if day < pd.Timestamp(start):
                continue
            market_ok = bool(market[day]) if day in market else None
            for cand in candidates(ctx, t):
                rows.append(Evaluated(evaluate(ctx, t, cand, symbol, s.tick_size, market_ok, events), t))
        found[symbol] = rows
    return found, used


def simulate_variant(
    found: dict[str, list[Evaluated]],
    used: dict[str, tuple[pd.DataFrame, Context]],
    settings: Settings,
    store: Store,
    label: str,
    start: date,
    intraday: bool,
    extra_exit: bool,
) -> Variant:
    outcomes = []
    no_data = 0
    for symbol, rows in found.items():
        candles, ctx = used[symbol]
        chosen = [e for e in rows if e.signal.ok and e.signal.signal_date >= pd.Timestamp(start)]
        if not chosen:
            continue
        swing_lows = ctx.swing_lows if extra_exit else None
        bars_by_day = _bars_by_day(store, symbol, start, candles) if intraday else {}
        for e in chosen:
            if not intraday:
                outcomes.append(simulate_signal(e.signal, candles, e.t, settings, swing_lows=swing_lows))
                continue
            entry = intraday_entry(e.signal, candles, e.t, bars_by_day, settings)
            no_data += entry.missing_days == settings.entry.valid_days
            if entry.status == "buy":
                outcomes.append(follow_exit(e.signal, candles, entry.day, entry.price, settings, entry.bars_after, swing_lows))
            else:
                status = {"cancelled": Status.CANCELLED, "expired": Status.EXPIRED, "unfinished": Status.UNFINISHED}
                outcomes.append(Outcome(e.signal, status[entry.status]))
    portfolio = run_portfolio([o.trade for o in outcomes if o.trade is not None], settings.risk)
    return Variant(label, start, tuple(outcomes), portfolio, no_data)


def _bars_by_day(store: Store, symbol: str, start: date, candles: pd.DataFrame) -> dict[date, pd.DataFrame]:
    """15-minute candles per day, scaled onto the daily candles. Days that cannot be matched are left out."""
    bars = store.intraday(symbol, start, candles["date"].iloc[-1].date())
    if bars.empty:
        return {}
    daily = {d.date(): (o, h, l) for d, o, h, l in zip(candles["date"], candles["open"], candles["high"], candles["low"])}
    out = {}
    for day, group in bars.groupby(bars["time"].dt.date):
        if day in daily:
            aligned = align_to_daily(group.reset_index(drop=True), *daily[day])
            if aligned is not None:
                out[day] = aligned
    return out


# --- report -----------------------------------------------------------------

HEADER = (
    "| Strategy | Trades | Win rate | Before costs | Net after costs | Tax | After tax | Money used | Worst fall |",
    "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
)


def render(
    found: dict[str, list[Evaluated]],
    main: Variant,
    comparisons: list[Variant],
    daily_long: Variant,
    simple: dict[date, BacktestResult],
    funds: dict[date, IndexFund],
    settings: Settings,
    events: Events,
    intraday_from: date | None = None,
) -> str:
    lines: list[str] = []
    add = lines.append
    provisional = not events.complete
    add("# Situation-based logic: development backtest" + (" (PROVISIONAL)" if provisional else ""))
    add("")
    if provisional:
        add(
            "**Provisional:** the results check is **not tested** (no past results dates). "
            + ("The RBI check uses scheduled decision dates from rbi.org.in." if events.rbi is not None
               else "The RBI check is also not applied (no RBI dates file).")
            + " These figures can change once results dates are tested."
        )
        add("")
    if events.rbi_unscheduled:
        add(
            "Unscheduled RBI decisions, listed and not used as blocks: "
            + ", ".join(str(d) for d in events.rbi_unscheduled) + ". Source: Reserve Bank of India, rbi.org.in."
        )
        add("")
    add(
        f"Main version, fixed before running: intraday checks on, standard exits, signals from {main.start} to the "
        "end of 2022. Everything else is a comparison. Development period only; the final test has not been run. "
        "The bid-ask spread check is live only and is treated as passed."
    )
    add("")
    add(f"- {SURVIVORSHIP}")
    if intraday_from is not None:
        add(
            f"- Angel One's 15-minute history starts on {intraday_from}, not at the start of 2016. Signals before "
            "then have no intraday data and fail (missing data counts as a failure)."
        )
    add(
        "- Angel One adjusts its daily and 15-minute history differently for corporate actions, so each day's "
        "15-minute candles are rescaled onto the daily candle. Days that cannot be matched count as missing."
    )
    add("")

    signals = [e.signal for rows in found.values() for e in rows if e.signal.signal_date >= pd.Timestamp(main.start)]
    add(f"## Funnel, {main.start} to 2022 (main version)")
    add("")
    add("A signal is a day with a setup's trigger candle in the right place. Each is counted at its first failing check.")
    add("")
    add("| Step | Signals left | Rejected here |")
    add("| --- | ---: | ---: |")
    left = len(signals)
    add(f"| Signals found | {left} | |")
    first = Counter(first_failure(s) for s in signals)
    statuses = Counter(str(o.status) for o in main.outcomes)
    skipped = Counter(s.reason for s in main.portfolio.skipped)
    steps = [(name, first.get(name, 0)) for name in CHECK_ORDER]
    steps += [
        ("Entry timing: no buy within 3 days", statuses[Status.EXPIRED]),
        ("Entry timing: stop reached first", statuses[Status.CANCELLED]),
        ("Data ends before the trade", statuses[Status.UNFINISHED]),
        (f"Loss limits: {DAILY_LIMIT}", skipped[DAILY_LIMIT]),
        (f"Loss limits: {ALREADY_HELD}", skipped[ALREADY_HELD]),
        (f"Loss limits: {PAUSED}", skipped[PAUSED]),
    ]
    for name, n in steps:
        left -= n
        add(f"| {name} | {left} | {n} |")
    add(f"| **Trades taken** | **{len(main.portfolio.taken)}** | |")
    add("")
    if main.no_intraday_data:
        add(f"{main.no_intraday_data} signals that passed every check had no 15-minute data on any trigger day.")
        add("")

    add(f"## By year, {main.start} to 2022 (main version)")
    add("")
    add("Counted by the year of the signal day, so each column adds up like the funnel above.")
    add("")
    for line in _by_year(signals, main):
        add(line)
    add("")

    add("## Every check on every signal")
    add("")
    add("How often each check failed, whether or not an earlier check had already failed.")
    add("")
    add("| Check | Recorded | Failed | Failed % |")
    add("| --- | ---: | ---: | ---: |")
    for name in CHECK_ORDER:
        recorded = [c for s in signals for c in s.checks if c.name == name]
        if recorded:
            failed = sum(1 for c in recorded if not c.passed)
            add(f"| {name} | {len(recorded)} | {failed} | {failed / len(recorded) * 100:.0f}% |")
    add("")
    situation = Counter(
        next(c.detail.split(":")[0] for c in s.checks if c.name == "Situation allows the setup") for s in signals
    )
    add("Signals by setup: " + ", ".join(f"{k} {v}" for k, v in sorted(Counter(s.pattern for s in signals).items())) + ".")
    add("Situation on those days: " + ", ".join(f"{k} {v}" for k, v in sorted(situation.items())) + ".")
    add("")

    add(f"## Results, {main.start} to 2022, after costs and tax")
    add("")
    add(
        "Money used is the most each strategy had in trades at once. The index fund row puts the main version's "
        "money (or ₹1,00,000 if it made no trades) into a Nifty 50 fund for the same years. Tax uses today's rules."
    )
    add("")
    add(HEADER[0])
    add(HEADER[1])
    add(_row(f"**MAIN** {main.label}", main.portfolio, settings))
    for v in comparisons:
        add(_row(v.label, v.portfolio, settings))
    for name in (BREAKOUT, HAMMER):
        add(_row(f"Simple {name} rule", simple[main.start].rules[name].portfolio, settings))
    add(_fund_row(funds[main.start], main.portfolio.peak_capital, settings))
    add("")
    for setup in SETUPS:
        trades = [t for t in main.portfolio.taken if t.pattern == setup]
        if trades:
            s = summarize(trades)
            add(f"- Main version, {setup}: {s.trades} trades, win rate {s.win_rate * 100:.0f}%, net {rupees(s.net)}.")
    add("")
    add(
        f"Pass test preview: the main version took {len(main.portfolio.taken)} trades; under "
        f"{settings.backtest.min_trades} does not pass."
    )
    add("")

    add(f"## {daily_long.start} to 2022, daily candles only (reported separately)")
    add("")
    add(HEADER[0])
    add(HEADER[1])
    add(_row(daily_long.label, daily_long.portfolio, settings))
    for name in (BREAKOUT, HAMMER):
        add(_row(f"Simple {name} rule", simple[daily_long.start].rules[name].portfolio, settings))
    add(_fund_row(funds[daily_long.start], daily_long.portfolio.peak_capital, settings))
    add("")
    return "\n".join(lines)


def _by_year(signals: list[Signal], main: Variant) -> list[str]:
    year = lambda sig: sig.signal_date.year
    years = sorted({year(sig) for sig in signals})
    first = {y: Counter(first_failure(sig) for sig in signals if year(sig) == y) for y in years}
    status = {y: Counter(str(o.status) for o in main.outcomes if year(o.signal) == y) for y in years}
    skipped = {y: Counter(sk.reason for sk in main.portfolio.skipped if sk.trade.signal_date.year == y) for y in years}
    taken = Counter(t.signal_date.year for t in main.portfolio.taken)
    rows = [("Signals found", {y: sum(1 for sig in signals if year(sig) == y) for y in years})]
    for name in CHECK_ORDER:
        counts = {y: first[y].get(name, 0) for y in years}
        if any(counts.values()) or name in ("Market above its average", "Situation allows the setup"):
            rows.append((f"Rejected: {name}", counts))
    rows += [
        ("Rejected: no buy within 3 days", {y: status[y][Status.EXPIRED] for y in years}),
        ("Rejected: stop reached first", {y: status[y][Status.CANCELLED] for y in years}),
        ("Data ends before the trade", {y: status[y][Status.UNFINISHED] for y in years}),
        (f"Skipped: {DAILY_LIMIT}", {y: skipped[y][DAILY_LIMIT] for y in years}),
        (f"Skipped: {ALREADY_HELD}", {y: skipped[y][ALREADY_HELD] for y in years}),
        (f"Skipped: {PAUSED}", {y: skipped[y][PAUSED] for y in years}),
        ("**Trades taken**", {y: taken.get(y, 0) for y in years}),
    ]
    net = {y: sum(t.net_pnl for t in main.portfolio.taken if t.signal_date.year == y) for y in years}
    out = ["| | " + " | ".join(str(y) for y in years) + " | Total |", "| --- |" + " ---: |" * (len(years) + 1)]
    for label, counts in rows:
        out.append(f"| {label} | " + " | ".join(str(counts[y]) for y in years) + f" | {sum(counts.values())} |")
    out.append("| Net after costs | " + " | ".join(rupees(net[y]) for y in years) + f" | {rupees(sum(net.values()))} |")
    return out


def _row(label: str, portfolio: PortfolioResult, settings: Settings) -> str:
    trades = list(portfolio.taken)
    s = summarize(trades)
    tax = trades_tax(trades, settings.tax)
    capital = portfolio.peak_capital
    fall_pct = f" ({s.max_drawdown / capital * 100:.0f}%)" if capital else ""
    return (
        f"| {label} | {s.trades} | {s.win_rate * 100:.1f}% | {rupees(s.gross)} | {rupees(s.net)} | {rupees(tax)} | "
        f"{rupees(s.net - tax)} | {rupees(capital)} | {rupees(s.max_drawdown)}{fall_pct} |"
    )


def _fund_row(fund: IndexFund, capital: float, settings: Settings) -> str:
    capital = capital or 100_000.0
    gain = capital * (fund.growth - 1)
    tax = sum(y.tax for y in tax_by_year({financial_year(fund.last_day): (0.0, gain)}, settings.tax))
    return (
        f"| Nifty 50 index fund, {fund.first_day} to {fund.last_day} | | | | {rupees(gain)} | {rupees(tax)} | "
        f"{rupees(gain - tax)} | {rupees(capital)} | {rupees(capital * fund.max_drawdown_pct / 100)} "
        f"({fund.max_drawdown_pct:.0f}%) |"
    )


def main() -> int:
    settings = load_settings()
    if not DB_PATH.exists():
        print("No Angel One data stored yet. Run: python -m tradeguide.data fetch")
        return 1
    store = Store()
    series, _ = load_history(store, [w.symbol for w in load_watchlist()], load_actions())
    b, start16 = settings.backtest, settings.situation.intraday_start
    index = load_index(store)
    index = index[index["date"] < pd.Timestamp(b.holdout_start)].reset_index(drop=True)
    events = load_events()
    found, used = evaluate_all(series, settings, b.start, b.holdout_start, index, events)
    variant = lambda label, start, intraday, extra: simulate_variant(found, used, settings, store, label, start, intraday, extra)
    main_v = variant("Intraday on, standard exits", start16, True, False)
    comparisons = [
        variant("Intraday off (daily entry), standard exits", start16, False, False),
        variant("Intraday on, extra swing-low exit", start16, True, True),
    ]
    daily_long = variant("Situation logic, daily entry, standard exits", b.start, False, False)
    simple = {start: run_backtest(series, settings, start, b.holdout_start, index, "Simple rules") for start in (start16, b.start)}
    funds = {start: index_fund(index, start, b.holdout_start, settings.benchmark.index_fund_expense_pct) for start in (start16, b.start)}
    text = render(found, main_v, comparisons, daily_long, simple, funds, settings, events, store.intraday_first_day())
    return _write(text, "situation-development.md")


if __name__ == "__main__":
    sys.exit(main())
