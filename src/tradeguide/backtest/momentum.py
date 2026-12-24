"""Backtest monthly momentum on the development period (docs/momentum-proposal.md).

    python -m tradeguide.backtest.momentum

Each variant runs on the Nifty 50 as it stood each month (the main result) and
on today's list (biased, shown only to measure the bias). Development period
only: no candle on or after the holdout start is read.
"""

from __future__ import annotations

import math
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from ..candles import CandleError, validate
from ..data.adjust import Adjustment, adjust_candles, load_actions
from ..data.history import Series, load_index, repair_slips
from ..data.store import DB_PATH, Store
from ..data.watchlist import load_watchlist
from ..membership import Membership, load_membership
from ..momentum import FILTERED, PLAIN, STEADY, VARIANTS, market_ok, ranking, rebalance
from ..risk import rupees
from ..settings import Settings, load_settings
from .__main__ import _write
from .costs import Charges, buy_fill, one_side_charges, sell_fill
from .run import _as_known_before
from .study import IndexFund, index_fund
from .tax import financial_year, tax_by_year


@dataclass
class Lot:
    symbol: str
    quantity: int
    bought: date
    value: float  # quantity × fill price
    charges: Charges


@dataclass(frozen=True)
class Sale:
    symbol: str
    quantity: int
    bought: date
    sold: date
    buy_value: float
    sell_value: float
    buy_charges: Charges
    sell_charges: Charges
    reason: str

    @property
    def taxable_gain(self) -> float:
        """Proceeds less cost; charges other than STT reduce the gain, STT does not."""
        costs = (self.buy_charges.total - self.buy_charges.stt) + (self.sell_charges.total - self.sell_charges.stt)
        return self.sell_value - self.buy_value - costs

    @property
    def long_term(self) -> bool:
        return (self.sold - self.bought).days > 365


@dataclass
class Run:
    variant: str
    universe: str
    equity: pd.Series  # value at each close: cash plus holdings at that close
    invested: pd.Series  # money in shares at each close
    sales: list[Sale]
    buys: list[Lot]
    charges: float
    tax: float
    final_value: float  # after selling everything on the last day, before tax
    capital: float
    gaps: Counter = field(default_factory=Counter)  # member symbol → months it could not be ranked
    rebalances: int = 0
    rebalances_with_gaps: int = 0  # month ends on which at least one member had no price

    @property
    def after_tax(self) -> float:
        return self.final_value - self.tax


def load_universe(store: Store, symbols: set[str], actions: list[Adjustment]) -> tuple[dict[str, Series], dict[str, list], list[str]]:
    """Checked, adjusted candles for each symbol. Unexplained price gaps are kept as real moves and listed.

    Leaving a share out for an unexplained gap would drop exactly the collapses
    (Yes Bank, Reliance Communications…) that momentum must be tested against.
    """
    instruments = store.instruments()
    series, gaps, missing = {}, {}, []
    for symbol in sorted(symbols):
        raw = store.candles(symbol)
        if raw.empty or symbol not in instruments:
            missing.append(symbol)
            continue
        raw, repaired = repair_slips(raw)
        adjusted, applied, unexplained = adjust_candles(symbol, raw, actions)
        if unexplained:
            gaps[symbol] = unexplained
        try:
            candles = validate(adjusted)
        except CandleError:
            missing.append(symbol)
            continue
        series[symbol] = Series(symbol, candles, instruments[symbol].tick_size, tuple(applied), repaired)
    return series, gaps, missing


def simulate(
    variant: str,
    universe: str,
    opens: pd.DataFrame,
    closes: pd.DataFrame,
    index_close: np.ndarray,
    members_on,
    ticks: dict[str, float],
    settings: Settings,
    start: date,
) -> Run:
    m, c = settings.momentum, settings.costs
    days = list(closes.index)
    month_ends = [k for k in range(len(days) - 1) if days[k].month != days[k + 1].month and days[k].date() >= start]
    decide = {k + 1: k for k in month_ends}  # execution day -> decision day
    first = month_ends[0] + 1
    cash = m.capital
    lots: dict[str, Lot] = {}
    sales: list[Sale] = []
    buys: list[Lot] = []
    charges = 0.0
    gaps: Counter = Counter()
    rebalances = with_gaps = 0
    equity, invested = {}, {}
    close_values = closes.to_numpy(dtype=float)
    open_values = opens.to_numpy(dtype=float)
    col = {s: j for j, s in enumerate(closes.columns)}

    def price_at(arr, symbol, k):
        value = arr[k, col[symbol]]
        return value if not math.isnan(value) else close_values[k - 1, col[symbol]] if k > 0 else math.nan

    for k in range(first, len(days)):
        if k in decide:
            t = decide[k]
            members = members_on(days[t].date())
            unseen = [s for s in members if s not in col or math.isnan(close_values[t, col[s]])]
            gaps.update(unseen)
            rebalances += 1
            with_gaps += bool(unseen)
            if variant == FILTERED and not market_ok(index_close, t, m.market_average_days):
                plan_sells, plan_buys, reasons = sorted(lots), [], {s: "Nifty 50 below its 200-day average" for s in lots}
            else:
                ranked = ranking(closes.iloc[: t + 1], t, members, m, steady=(variant == STEADY))
                rb = rebalance(set(lots), ranked, members, m)
                plan_sells, plan_buys, reasons = list(rb.sells), list(rb.buys), rb.reasons
            day = days[k].date()
            for symbol in plan_sells:
                lot = lots.pop(symbol)
                fill = sell_fill(price_at(open_values, symbol, k), c, ticks.get(symbol, 0.05))
                value = lot.quantity * fill
                fee = one_side_charges(value, False, c)
                cash += value - fee.total
                charges += fee.total
                sales.append(Sale(symbol, lot.quantity, lot.bought, day, lot.value, value, lot.charges, fee, reasons[symbol]))
            worth = cash + sum(l.quantity * price_at(open_values, s, k) for s, l in lots.items())
            slot = worth / m.holdings
            for symbol in plan_buys:
                price = price_at(open_values, symbol, k)
                if math.isnan(price):
                    continue
                fill = buy_fill(price, c, ticks.get(symbol, 0.05))
                qty = int(min(slot, cash) // fill)
                while qty > 0 and qty * fill + one_side_charges(qty * fill, True, c).total > cash:
                    qty -= 1
                if qty == 0:
                    continue
                fee = one_side_charges(qty * fill, True, c)
                cash -= qty * fill + fee.total
                charges += fee.total
                lot = Lot(symbol, qty, day, qty * fill, fee)
                lots[symbol] = lot
                buys.append(lot)
        held = sum(l.quantity * price_at(close_values, s, k) for s, l in lots.items())
        equity[days[k]] = cash + held
        invested[days[k]] = held

    last = len(days) - 1
    for symbol, lot in sorted(lots.items()):
        fill = sell_fill(price_at(close_values, symbol, last), c, ticks.get(symbol, 0.05))
        value = lot.quantity * fill
        fee = one_side_charges(value, False, c)
        cash += value - fee.total
        charges += fee.total
        sales.append(Sale(symbol, lot.quantity, lot.bought, days[last].date(), lot.value, value, lot.charges, fee, "end of the test"))
    gains: dict[int, tuple[float, float]] = {}
    for sale in sales:
        year = financial_year(sale.sold)
        short, long_ = gains.get(year, (0.0, 0.0))
        gains[year] = (short, long_ + sale.taxable_gain) if sale.long_term else (short + sale.taxable_gain, long_)
    tax = round(sum(y.tax for y in tax_by_year(gains, settings.tax)), 2)
    return Run(variant, universe, pd.Series(equity), pd.Series(invested), sales, buys, round(charges, 2), tax,
               round(cash, 2), m.capital, gaps, rebalances, with_gaps)


# --- figures ----------------------------------------------------------------


def worst_fall(equity: pd.Series) -> tuple[float, float]:
    peaks = equity.cummax()
    fall = peaks - equity
    k = fall.idxmax()
    return float(fall[k]), float(fall[k] / peaks[k] * 100)


def longest_below_peak(equity: pd.Series) -> tuple[int, date | None, date | None]:
    """Trading days in the longest stretch below a previous peak, and when it ran."""
    below = (equity < equity.cummax()).to_numpy()
    best = run = 0
    best_end = None
    for i, flag in enumerate(below):
        run = run + 1 if flag else 0
        if run > best:
            best, best_end = run, i
    if best_end is None:
        return 0, None, None
    return best, equity.index[best_end - best + 1].date(), equity.index[best_end].date()


def yearly(equity: pd.Series, capital: float) -> dict[int, float]:
    out, previous = {}, capital
    for year, values in equity.groupby(equity.index.year):
        out[int(year)] = round((values.iloc[-1] / previous - 1) * 100, 1)
        previous = values.iloc[-1]
    return out


def fund_after_tax(fund: IndexFund, capital: float, settings: Settings) -> tuple[float, float]:
    gain = capital * (fund.growth - 1)
    tax = sum(y.tax for y in tax_by_year({financial_year(fund.last_day): (0.0, gain)}, settings.tax))
    return capital + gain, tax


def render(runs: dict[tuple[str, str], Run], fund: IndexFund, fund_equity: pd.Series, settings: Settings,
           no_data: list[str], kept_gaps: dict, membership: Membership, start: date, end: date) -> str:
    m = settings.momentum
    lines: list[str] = []
    add = lines.append
    add("# Monthly momentum: development backtest")
    add("")
    add("**Read this first**")
    add("")
    add("- **The membership file has not been reviewed by you yet.** The Nifty 50 as it stood each month comes from "
        "config/nifty50_history.csv, built from Wikipedia's dated replacement list; check it before relying on this.")
    add("- **No risk rule for momentum has been decided.** The ₹500 per trade, ₹1,000 a day and ₹2,000 total limits "
        "were made for stop-loss swing trades and are not applied here.")
    add(f"- Development period only: first trades on {start}, last valuation on {end} (everything sold at that "
        f"close), with {rupees(m.capital)} in {m.holdings} slots. The untouched period from "
        f"{settings.backtest.holdout_start} was not read.")
    add("- Costs: Angel One delivery charges on every buy and sell, and 0.1% slippage each side. Tax: today's "
        "rules for every year, short- or long-term by holding time, losses carried forward. Dividends are not counted.")
    add("")

    add("## Results on the Nifty 50 as it stood each month")
    add("")
    add(_table_header())
    for variant in (PLAIN, FILTERED, STEADY):
        add(_row(VARIANTS[variant], runs[(variant, "history")], settings))
    value, tax = fund_after_tax(fund, m.capital, settings)
    fall_rs, fall_pct = worst_fall(fund_equity)
    below, b_from, b_to = longest_below_peak(fund_equity)
    years = (fund.last_day - fund.first_day).days / 365.25
    add(f"| Nifty 50 index fund | {rupees(value)} | {rupees(tax)} | {rupees(value - tax)} | "
        f"{((value - tax) / m.capital) ** (1 / years) * 100 - 100:+.1f}% | (0.22% yearly fee) | "
        f"{rupees(fall_rs)} ({fall_pct:.1f}%) | {below} days ({b_from} to {b_to}) | 0 | | — |")
    add("")
    add(f"Worst-fall limit (yours): 1% of the most money in trades at once. The last column shows that limit for each "
        "variant and whether its worst fall stayed within it.")
    add("")

    add("## Yearly returns (point-in-time membership)")
    add("")
    fund_years = yearly(fund_equity, m.capital)
    by_variant = {v: yearly(runs[(v, "history")].equity, m.capital) for v in (PLAIN, FILTERED, STEADY)}
    add("| Year | A | B | C | Index fund |")
    add("| --- | ---: | ---: | ---: | ---: |")
    for year in sorted(fund_years):
        cells = [f"{by_variant[v].get(year, math.nan):+.1f}%" for v in (PLAIN, FILTERED, STEADY)]
        add(f"| {year} | " + " | ".join(cells) + f" | {fund_years[year]:+.1f}% |")
    add("")

    add("## The same variants on today's list (biased)")
    add("")
    add("Today's 50 members applied to every past month. Momentum buys recent winners, and today's list is made of "
        "past winners, so this flatters the result. Shown only to measure the bias; never used to choose.")
    add("")
    add(_table_header())
    for variant in (PLAIN, FILTERED, STEADY):
        add(_row(VARIANTS[variant] + " (today's list)", runs[(variant, "today")], settings))
    add("")
    add("| Variant | After tax, point-in-time | After tax, today's list | Difference |")
    add("| --- | ---: | ---: | ---: |")
    for variant in (PLAIN, FILTERED, STEADY):
        a, b = runs[(variant, "history")].after_tax, runs[(variant, "today")].after_tax
        add(f"| {variant} | {rupees(a)} | {rupees(b)} | {rupees(b - a)} |")
    add("")

    add("## Data gaps and survivorship")
    add("")
    base = runs[(PLAIN, "history")]
    history_gaps = base.gaps
    add(f"- Former members with no Angel One data at all: {', '.join(no_data) or 'none'}. They could never be ranked "
        "or held, so the test misses whatever they did while in the index.")
    if history_gaps:
        add("- Month ends on which a member could not be ranked because it had no price, per share: "
            + ", ".join(f"{s} {n}" for s, n in sorted(history_gaps.items(), key=lambda kv: (-kv[1], kv[0]))) + ".")
        add(f"- On {base.rebalances_with_gaps} of {base.rebalances} monthly rebalances the index had at least one "
            "member the test could not see. HDFC Ltd, a member for the whole period, is the biggest gap. Whether "
            "the missing members would have helped or hurt is unknown, so the result could be off in either direction.")
    if kept_gaps:
        add("- Price gaps over 25% that match no usual split or bonus ratio, kept as real moves (not checked against "
            "company announcements): " + ", ".join(f"{s} on {', '.join(str(u.date) for u in us)}" for s, us in sorted(kept_gaps.items())) + ".")
    add("- Membership changes come from Wikipedia and were not checked against NSE's press releases. NSE's temporary "
        "additions for demergers, if any, are not in that list.")
    add("")
    return "\n".join(lines)


def _table_header() -> str:
    return ("| Strategy | End value before tax | Tax | After tax | Yearly, after tax | Charges | Worst fall | "
            "Longest below a peak | Buys a year | Average holding | Within your 1% limit? |\n"
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | --- |")


def _row(label: str, run: Run, settings: Settings) -> str:
    fall_rs, fall_pct = worst_fall(run.equity)
    below, b_from, b_to = longest_below_peak(run.equity)
    years = (run.equity.index[-1] - run.equity.index[0]).days / 365.25
    cagr = (run.after_tax / run.capital) ** (1 / years) * 100 - 100 if run.after_tax > 0 else math.nan
    holds = [(s.sold - s.bought).days for s in run.sales]
    peak = float(run.invested.max())
    limit = peak * settings.backtest.max_drawdown_pct / 100
    verdict = f"{'yes' if fall_rs <= limit else 'no'}: limit {rupees(limit)}"
    return (
        f"| {label} | {rupees(run.final_value)} | {rupees(run.tax)} | {rupees(run.after_tax)} | {cagr:+.1f}% | "
        f"{rupees(run.charges)} | {rupees(fall_rs)} ({fall_pct:.1f}%) | {below} days ({b_from} to {b_to}) | "
        f"{len(run.buys) / years:.1f} | {np.mean(holds):.0f} days | {verdict} |"
    )


def main() -> int:
    settings = load_settings()
    if not DB_PATH.exists():
        print("No Angel One data stored yet. Run: python -m tradeguide.data fetch")
        return 1
    b = settings.backtest
    today = {w.symbol for w in load_watchlist()}
    membership = load_membership(today)
    ever = membership.ever(settings.data.history_start, b.holdout_start)
    store = Store()
    series, kept_gaps, no_data = load_universe(store, ever | today, load_actions())
    index = load_index(store)
    index = index[index["date"] < pd.Timestamp(b.holdout_start)].reset_index(drop=True)
    calendar = pd.DatetimeIndex(index["date"])
    opens = pd.DataFrame(index=calendar)
    closes = pd.DataFrame(index=calendar)
    for symbol, s in sorted(series.items()):
        candles = _as_known_before(s.candles, s, b.holdout_start).set_index("date")
        opens[symbol] = candles["open"].reindex(calendar)
        closes[symbol] = candles["close"].reindex(calendar).ffill(limit=5)
    ticks = {symbol: s.tick_size for symbol, s in series.items()}
    index_close = index["close"].to_numpy(dtype=float)
    runs = {}
    for variant in (PLAIN, FILTERED, STEADY):
        runs[(variant, "history")] = simulate(variant, "history", opens, closes, index_close, membership.on,
                                              ticks, settings, b.start)
        runs[(variant, "today")] = simulate(variant, "today", opens, closes, index_close, lambda d: frozenset(today),
                                            ticks, settings, b.start)
    first_day = runs[(PLAIN, "history")].equity.index[0].date()
    fund = index_fund(index, first_day, b.holdout_start, settings.benchmark.index_fund_expense_pct)
    rows = index[index["date"] >= pd.Timestamp(first_day)]
    fee = (1 - settings.benchmark.index_fund_expense_pct / 100) ** ((rows["date"] - rows["date"].iloc[0]).dt.days / 365)
    fund_equity = pd.Series((rows["close"] / rows["open"].iloc[0] * fee * settings.momentum.capital).to_numpy(),
                            index=pd.DatetimeIndex(rows["date"]))
    last_day = runs[(PLAIN, "history")].equity.index[-1].date()
    text = render(runs, fund, fund_equity, settings, sorted(set(no_data) & ever), kept_gaps, membership, first_day, last_day)
    return _write(text, "momentum-development.md")


if __name__ == "__main__":
    sys.exit(main())
