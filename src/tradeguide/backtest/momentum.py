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
from ..momentum import (
    ABSOLUTE,
    FILTERED,
    HIGH,
    MANAGED,
    PLAIN,
    SCORE_OF,
    STEADY,
    VARIANTS,
    invested_share,
    market_ok,
    ranking,
    rebalance,
    scores,
)
from ..risk import rupees
from ..settings import PROJECT_ROOT, Settings, load_settings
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
    pauses: list = field(default_factory=list)  # days the risk pause fired

    @property
    def completed_trades(self) -> int:
        """Shares sold in full or at the end; trims of a kept holding are not counted as trades."""
        return sum(1 for sale in self.sales if sale.reason != "trimmed to its target")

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
    pause: bool = False,
) -> Run:
    """One variant from `start` to the end of the data.

    With `pause` (the momentum risk rule), a close more than `pause_fall_pct` below
    the highest close since the strategy last started sells everything at the next
    open; buying starts again at the following monthly rebalance.
    """
    m, c = settings.momentum, settings.costs
    days = list(closes.index)
    month_ends = [k for k in range(len(days) - 1) if days[k].month != days[k + 1].month and days[k].date() >= start]
    decide = {k + 1: k for k in month_ends}  # execution day -> decision day
    first = month_ends[0] + 1
    cash = m.capital
    lots: dict[str, list[Lot]] = {}
    sales: list[Sale] = []
    buys: list[Lot] = []
    charges = 0.0
    gaps: Counter = Counter()
    rebalances = with_gaps = 0
    equity, invested = {}, {}
    pauses: list[date] = []
    pending_pause = paused = False
    peak = None
    close_values = closes.to_numpy(dtype=float)
    open_values = opens.to_numpy(dtype=float)
    col = {s: j for j, s in enumerate(closes.columns)}

    def price_at(arr, symbol, k):
        value = arr[k, col[symbol]]
        return value if not math.isnan(value) else close_values[k - 1, col[symbol]] if k > 0 else math.nan

    def held_value(arr, k):
        return sum(lot.quantity * price_at(arr, sym, k) for sym, held in lots.items() for lot in held)

    def sell(symbol, quantity, k, reason):
        """Sell `quantity` shares of `symbol` at day k's open, oldest lots first."""
        nonlocal cash, charges
        fill = sell_fill(price_at(open_values, symbol, k), c, ticks.get(symbol, 0.05))
        while quantity > 0 and lots.get(symbol):
            lot = lots[symbol][0]
            part = min(quantity, lot.quantity)
            share = part / lot.quantity
            value = part * fill
            fee = one_side_charges(value, False, c)
            cash += value - fee.total
            charges += fee.total
            sales.append(Sale(symbol, part, lot.bought, days[k].date(), lot.value * share, value,
                              _scaled(lot.charges, share), fee, reason))
            if part == lot.quantity:
                lots[symbol].pop(0)
            else:
                lots[symbol][0] = Lot(symbol, lot.quantity - part, lot.bought, lot.value * (1 - share),
                                      _scaled(lot.charges, 1 - share))
            quantity -= part
        if not lots.get(symbol):
            lots.pop(symbol, None)

    def buy(symbol, money, k):
        """Buy whole shares of `symbol` with up to `money` at day k's open."""
        nonlocal cash, charges
        price = price_at(open_values, symbol, k)
        if math.isnan(price) or money <= 0:
            return
        fill = buy_fill(price, c, ticks.get(symbol, 0.05))
        qty = int(min(money, cash) // fill)
        while qty > 0 and qty * fill + one_side_charges(qty * fill, True, c).total > cash:
            qty -= 1
        if qty == 0:
            return
        fee = one_side_charges(qty * fill, True, c)
        cash -= qty * fill + fee.total
        charges += fee.total
        lot = Lot(symbol, qty, days[k].date(), qty * fill, fee)
        lots.setdefault(symbol, []).append(lot)
        buys.append(lot)

    for k in range(first, len(days)):
        sold_for_pause = False
        if pending_pause:
            for symbol in sorted(lots):
                sell(symbol, sum(l.quantity for l in lots[symbol]), k,
                     f"risk pause: fell {m.pause_fall_pct:g}% from its peak")
            pending_pause, paused, sold_for_pause = False, True, True
        if k in decide and not sold_for_pause:
            if paused:
                paused, peak = False, None
            t = decide[k]
            members = members_on(days[t].date())
            unseen = [s for s in members if s not in col or math.isnan(close_values[t, col[s]])]
            gaps.update(unseen)
            rebalances += 1
            with_gaps += bool(unseen)
            if variant == FILTERED and not market_ok(index_close, t, m.market_average_days):
                plan_sells, plan_buys, reasons = sorted(lots), [], {s: "Nifty 50 below its 200-day average" for s in lots}
            else:
                ranked = ranking(closes.iloc[: t + 1], t, members, m, kind=SCORE_OF[variant],
                                 positive_only=(variant == ABSOLUTE))
                rb = rebalance(set(lots), ranked, members, m)
                plan_sells, plan_buys, reasons = list(rb.sells), list(rb.buys), dict(rb.reasons)
                if variant == ABSOLUTE:
                    own = scores(closes.iloc[: t + 1], t, members, m, "return")
                    for symbol in plan_sells:
                        if symbol in own and own[symbol] <= 0:
                            reasons[symbol] = "own 12-to-1-month return not above zero"
            for symbol in plan_sells:
                sell(symbol, sum(l.quantity for l in lots[symbol]), k, reasons[symbol])
            worth = cash + held_value(open_values, k)
            share = 1.0
            if variant == MANAGED:
                share = invested_share(closes.iloc[: t + 1], t, set(lots) | set(plan_buys), m)
            slot = worth * share / m.holdings
            band = m.rebalance_band_pct / 100
            top_ups = []
            if variant == MANAGED:
                for symbol in sorted(lots):
                    price = price_at(open_values, symbol, k)
                    value = sum(l.quantity for l in lots[symbol]) * price
                    if value > slot * (1 + band):
                        sell(symbol, int((value - slot) // price), k, "trimmed to its target")
                    elif value < slot * (1 - band):
                        top_ups.append((symbol, slot - value))
            for symbol in plan_buys:
                buy(symbol, slot, k)
            for symbol, money in top_ups:
                buy(symbol, money, k)
        held = held_value(close_values, k)
        equity[days[k]] = cash + held
        invested[days[k]] = held
        if pause and not paused and held > 0:
            peak = max(peak or equity[days[k]], equity[days[k]])
            if equity[days[k]] < peak * (1 - m.pause_fall_pct / 100):
                pending_pause = True
                pauses.append(days[k].date())

    last = len(days) - 1
    for symbol in sorted(lots):
        for lot in list(lots[symbol]):
            fill = sell_fill(price_at(close_values, symbol, last), c, ticks.get(symbol, 0.05))
            value = lot.quantity * fill
            fee = one_side_charges(value, False, c)
            cash += value - fee.total
            charges += fee.total
            sales.append(Sale(symbol, lot.quantity, lot.bought, days[last].date(), lot.value, value, lot.charges, fee,
                              "end of the test"))
    gains: dict[int, tuple[float, float]] = {}
    for sale in sales:
        year = financial_year(sale.sold)
        short, long_ = gains.get(year, (0.0, 0.0))
        gains[year] = (short, long_ + sale.taxable_gain) if sale.long_term else (short + sale.taxable_gain, long_)
    tax = round(sum(y.tax for y in tax_by_year(gains, settings.tax)), 2)
    return Run(variant, universe, pd.Series(equity), pd.Series(invested), sales, buys, round(charges, 2), tax,
               round(cash, 2), m.capital, gaps, rebalances, with_gaps, pauses)


def _scaled(ch: Charges, share: float) -> Charges:
    return Charges(*(round(getattr(ch, f) * share, 2) for f in Charges.__dataclass_fields__))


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


def monthly_returns(equity: pd.Series) -> pd.Series:
    """Month-end to month-end returns of an equity curve (the first month from the starting value)."""
    ends = equity.groupby([equity.index.year, equity.index.month]).last()
    return ends.pct_change().dropna()


def statistics(run: Run, fund_equity: pd.Series) -> dict:
    """Information only, not judged: Sharpe of monthly returns (no risk-free rate), Calmar, correlation with the index."""
    months = monthly_returns(run.equity)
    index_months = monthly_returns(fund_equity.loc[run.equity.index[0] :])
    both = pd.concat([months, index_months], axis=1, join="inner")
    years = (run.equity.index[-1] - run.equity.index[0]).days / 365.25
    cagr = (run.final_value / run.capital) ** (1 / years) - 1 if run.final_value > 0 else math.nan
    _, fall_pct = worst_fall(run.equity)
    return {
        "months": int(len(months)),
        "sharpe": float(months.mean() / months.std(ddof=1) * math.sqrt(12)) if len(months) > 1 else math.nan,
        "calmar": float(cagr * 100 / fall_pct) if fall_pct > 0 else math.nan,
        "correlation": float(both.iloc[:, 0].corr(both.iloc[:, 1])) if len(both) > 2 else math.nan,
    }


def pass_rule(run: Run, fund_equity: pd.Series, settings: Settings) -> list[tuple[str, bool, str]]:
    """Your pass rule for monthly momentum (docs/decisions.md): months, completed trades, profit, worst fall."""
    m = settings.momentum
    stats = statistics(run, fund_equity)
    _, fall_pct = worst_fall(run.equity)
    _, index_fall = worst_fall(fund_equity.loc[run.equity.index[0] :])
    return [
        ("Monthly returns", stats["months"] >= m.min_monthly_returns, f"{stats['months']} (needs {m.min_monthly_returns})"),
        ("Completed trades", run.completed_trades >= m.min_completed_trades,
         f"{run.completed_trades} (needs {m.min_completed_trades})"),
        ("Profit after all costs", run.final_value > run.capital, f"{rupees(run.final_value - run.capital)} before tax"),
        ("Worst fall", fall_pct <= index_fall, f"{fall_pct:.1f}% (needs no worse than the index fund's {index_fall:.1f}%)"),
    ]


def fund_after_tax(fund: IndexFund, capital: float, settings: Settings) -> tuple[float, float]:
    gain = capital * (fund.growth - 1)
    tax = sum(y.tax for y in tax_by_year({financial_year(fund.last_day): (0.0, gain)}, settings.tax))
    return capital + gain, tax


def render(runs: dict[tuple[str, str], Run], fund: IndexFund, fund_equity: pd.Series, settings: Settings,
           no_data: list[str], kept_gaps: dict, membership: Membership, start: date, end: date,
           checks: dict | None = None) -> str:
    m = settings.momentum
    lines: list[str] = []
    add = lines.append
    add("# Monthly momentum: development backtest")
    add("")
    add("**Read this first**")
    add("")
    add("- **The membership file has not been reviewed by you yet.** The Nifty 50 as it stood each month comes from "
        "config/nifty50_history.csv, built from Wikipedia's dated replacement list; check it before relying on this.")
    add(f"- **Risk rule (chosen by Claude at your request, docs/decisions.md):** momentum has its own capital and a "
        f"pause that sells everything at a {m.pause_fall_pct:g}% fall from the peak, re-entering at the next monthly "
        "rebalance. It applies to D, E and F. The ₹500 / ₹1,000 / ₹2,000 limits are for swing trades only.")
    add("- **Worst-fall limit:** no worse than the Nifty 50 index fund's worst fall over the same period "
        "(chosen by Claude at your request; your 1% returns if `backtest.max_drawdown_vs_index` is false).")
    add(f"- Development period only: first trades on {start}, last valuation on {end} (everything sold at that "
        f"close), with {rupees(m.capital)} in {m.holdings} slots. The untouched period from "
        f"{settings.backtest.holdout_start} was not read.")
    add("- Costs: Angel One delivery charges on every buy and sell, and 0.1% slippage each side. Tax: today's "
        "rules for every year, short- or long-term by holding time, losses carried forward. Dividends are not counted.")
    add("")

    add("## Results on the Nifty 50 as it stood each month")
    add("")
    value, tax = fund_after_tax(fund, m.capital, settings)
    fall_rs, fall_pct = worst_fall(fund_equity)
    add(_table_header())
    for key in _history_keys(runs):
        add(_row(_label(key), runs[key], settings, fall_pct))
    below, b_from, b_to = longest_below_peak(fund_equity)
    years = (fund.last_day - fund.first_day).days / 365.25
    add(f"| Nifty 50 index fund | {rupees(value)} | {rupees(tax)} | {rupees(value - tax)} | "
        f"{((value - tax) / m.capital) ** (1 / years) * 100 - 100:+.1f}% | (0.22% yearly fee) | "
        f"{rupees(fall_rs)} ({fall_pct:.1f}%) | {below} days ({b_from} to {b_to}) | 0 | | 100% | — |")
    add("")
    add(f"The last column compares each worst fall with the index fund's {fall_pct:.1f}%. Main version: "
        "**D with the risk pause**, fixed before running; everything else is a comparison.")
    add("")
    add("## Pass test preview (development period only)")
    add("")
    add(f"The spec's test, which counts only on the untouched data: at least {settings.backtest.min_trades} completed "
        "trades, a profit after all costs, and a worst fall within the limit. \"Beats the index\" is shown as well, "
        "because otherwise the index fund is the better choice.")
    add("")
    add("| Strategy | Completed trades (a year) | Profit after costs | Worst fall vs index | Beats the index after tax | Risk pauses |")
    add("| --- | ---: | --- | --- | --- | --- |")
    fund_after = value - tax
    for key in _history_keys(runs):
        run = runs[key]
        years = (run.equity.index[-1] - run.equity.index[0]).days / 365.25
        f_rs, f_pct = worst_fall(run.equity)
        add(f"| {_label(key)} | {run.completed_trades} ({run.completed_trades / years:.1f}) | "
            f"{'yes' if run.final_value > run.capital else 'no'} | "
            f"{'within' if f_pct <= fall_pct else 'worse'} ({f_pct:.1f}% vs {fall_pct:.1f}%) | "
            f"{'yes' if run.after_tax > fund_after else 'no'} | "
            f"{', '.join(str(d) for d in run.pauses) or 'none'} |")
    add("")
    add(f"Your pass rule for monthly momentum (docs/decisions.md) replaces the {settings.backtest.min_trades}-trade "
        f"count: at least {m.min_monthly_returns} monthly returns and {m.min_completed_trades} completed trades on the "
        "untouched data, a profit after costs, and a worst fall no worse than the index fund's. Preview on the "
        "development period, with the ratios that are reported but not judged:")
    add("")
    add("| Strategy | Monthly returns | Completed trades | Profit | Worst fall | Would pass | Sharpe | Calmar | Correlation with the Nifty 50 |")
    add("| --- | ---: | ---: | --- | --- | --- | ---: | ---: | ---: |")
    for key in _history_keys(runs):
        rule = pass_rule(runs[key], fund_equity, settings)
        st = statistics(runs[key], fund_equity)
        cells = " | ".join(("pass" if ok else "FAIL") + f" ({detail.split(' (')[0]})" for _, ok, detail in rule)
        add(f"| {_label(key)} | {cells} | {'yes' if all(ok for _, ok, _ in rule) else 'no'} | "
            f"{st['sharpe']:.2f} | {st['calmar']:.2f} | {st['correlation']:.2f} |")
    fund_run_stats = _fund_statistics(fund_equity)
    add(f"| Nifty 50 index fund | {fund_run_stats['months']} | | | | | {fund_run_stats['sharpe']:.2f} | "
        f"{fund_run_stats['calmar']:.2f} | 1.00 |")
    add("")
    add("Sharpe uses no risk-free rate, because idle cash earns 0% here; that understates strategies that hold cash, "
        "such as D.")
    add("")

    add("## Yearly returns (point-in-time membership)")
    add("")
    fund_years = yearly(fund_equity, m.capital)
    keys = _history_keys(runs)
    by_variant = {key: yearly(runs[key].equity, m.capital) for key in keys}
    add("| Year | " + " | ".join(_short(key) for key in keys) + " | Index fund |")
    add("| --- |" + " ---: |" * (len(keys) + 1))
    for year in sorted(fund_years):
        cells = [f"{by_variant[key].get(year, math.nan):+.1f}%" for key in keys]
        add(f"| {year} | " + " | ".join(cells) + f" | {fund_years[year]:+.1f}% |")
    add("")

    add("## The same variants on today's list (biased)")
    add("")
    add("Today's 50 members applied to every past month. Momentum buys recent winners, and today's list is made of "
        "past winners, so this flatters the result. Shown only to measure the bias; never used to choose.")
    add("")
    add(_table_header())
    today_keys = [k for k in runs if k[1] == "today"]
    for key in today_keys:
        add(_row(_label(key) + " (today's list)", runs[key], settings, fall_pct))
    add("")
    add("| Variant | After tax, point-in-time | After tax, today's list | Difference |")
    add("| --- | ---: | ---: | ---: |")
    for key in today_keys:
        twin = (key[0], "history", *key[2:])
        a, b = runs[twin].after_tax, runs[key].after_tax
        add(f"| {_short(key)} | {rupees(a)} | {rupees(b)} | {rupees(b - a)} |")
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
    if checks:
        add("## Membership checks")
        add("")
        add(f"- Month-ends checked: {checks['months']}; every one has exactly 50 members: "
            f"{'yes' if checks['all_50'] else 'NO, see ' + ', '.join(checks['not_50'])}.")
        add("- An equal-weight basket of each month's members, compared month by month with the real Nifty 50 "
            "(which is weighted by company size, so the two never match exactly):")
        add("")
        add("| Members used | Correlation of monthly returns | Tracking difference, yearly | Average gap a year |")
        add("| --- | ---: | ---: | ---: |")
        for name, row in checks["tracking"].items():
            add(f"| {name} | {row['corr']:.3f} | {row['te']:.1f}% | {row['gap']:+.1f}% |")
        add("")
        better = checks["tracking"]["As it stood each month"]["te"] < checks["tracking"]["Today's list"]["te"]
        add("The month-by-month list " + ("tracks the index more closely than today's list, as it should if it is right."
            if better else "does NOT track the index more closely than today's list: check the file before relying on it."))
        add("")
    return "\n".join(lines)


def _fund_statistics(fund_equity: pd.Series) -> dict:
    months = monthly_returns(fund_equity)
    years = (fund_equity.index[-1] - fund_equity.index[0]).days / 365.25
    cagr = (fund_equity.iloc[-1] / fund_equity.iloc[0]) ** (1 / years) - 1
    _, fall_pct = worst_fall(fund_equity)
    return {"months": int(len(months)), "sharpe": float(months.mean() / months.std(ddof=1) * math.sqrt(12)),
            "calmar": float(cagr * 100 / fall_pct)}


def _history_keys(runs) -> list:
    return [k for k in runs if k[1] == "history"]


def _label(key) -> str:
    variant, _, *rest = key
    return VARIANTS[variant] + (", with risk pause" if rest and rest[0] == "pause" else
                                ", no pause" if variant in (MANAGED, HIGH, ABSOLUTE) else "")


def _short(key) -> str:
    variant, _, *rest = key
    return variant + ("+pause" if rest and rest[0] == "pause" else "")


def _table_header() -> str:
    return ("| Strategy | End value before tax | Tax | After tax | Yearly, after tax | Charges | Worst fall | "
            "Longest below a peak | Buys a year | Average holding | Average in shares | Worst fall within the index's? |\n"
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | --- |")


def _row(label: str, run: Run, settings: Settings, index_fall_pct: float) -> str:
    fall_rs, fall_pct = worst_fall(run.equity)
    below, b_from, b_to = longest_below_peak(run.equity)
    years = (run.equity.index[-1] - run.equity.index[0]).days / 365.25
    cagr = (run.after_tax / run.capital) ** (1 / years) * 100 - 100 if run.after_tax > 0 else math.nan
    holds = [(s.sold - s.bought).days for s in run.sales]
    verdict = f"{'yes' if fall_pct <= index_fall_pct else 'no'} ({fall_pct:.1f}% vs {index_fall_pct:.1f}%)"
    return (
        f"| {label} | {rupees(run.final_value)} | {rupees(run.tax)} | {rupees(run.after_tax)} | {cagr:+.1f}% | "
        f"{rupees(run.charges)} | {rupees(fall_rs)} ({fall_pct:.1f}%) | {below} days ({b_from} to {b_to}) | "
        f"{len(run.buys) / years:.1f} | {np.mean(holds):.0f} days | {(run.invested / run.equity).mean() * 100:.0f}% | "
        f"{verdict} |"
    )


def membership_checks(membership: Membership, today: set[str], closes: pd.DataFrame, index: pd.DataFrame,
                      start: date) -> dict:
    """Count members per month-end, and compare equal-weight baskets of members with the Nifty 50."""
    days = list(closes.index)
    ends = [k for k in range(len(days) - 1) if days[k].month != days[k + 1].month and days[k].date() >= start]
    not_50 = [str(days[k].date()) for k in ends if len(membership.on(days[k].date())) != 50]
    index_close = pd.Series(index["close"].to_numpy(dtype=float), index=pd.DatetimeIndex(index["date"]))
    values = closes.to_numpy(dtype=float)
    col = {s: j for j, s in enumerate(closes.columns)}
    tracking = {}
    for name, members_on in (("As it stood each month", membership.on), ("Today's list", lambda d: today)):
        diffs, basket, nifty = [], [], []
        for a, z in zip(ends, ends[1:]):
            rets = [values[z, col[s]] / values[a, col[s]] - 1 for s in members_on(days[a].date())
                    if s in col and not math.isnan(values[a, col[s]]) and not math.isnan(values[z, col[s]])]
            if not rets:
                continue
            r_basket = float(np.mean(rets))
            r_nifty = float(index_close.iloc[z] / index_close.iloc[a] - 1)
            basket.append(r_basket)
            nifty.append(r_nifty)
            diffs.append(r_basket - r_nifty)
        tracking[name] = {
            "corr": float(np.corrcoef(basket, nifty)[0, 1]),
            "te": float(np.std(diffs, ddof=1) * math.sqrt(12) * 100),
            "gap": float(np.mean(diffs) * 12 * 100),
        }
    return {"months": len(ends), "all_50": not not_50, "not_50": not_50, "tracking": tracking}


FINAL_RECORD = PROJECT_ROOT / "reports" / "momentum-final-test.json"


SUMMARY = PROJECT_ROOT / "reports" / "momentum-summary.json"


def _write_summary(run: Run, fund_equity: pd.Series, fund: IndexFund, settings: Settings) -> None:
    """Key figures of the main version for the momentum page of the screens."""
    import json

    years = (run.equity.index[-1] - run.equity.index[0]).days / 365.25
    value, tax = fund_after_tax(fund, settings.momentum.capital, settings)
    stats = statistics(run, fund_equity)
    SUMMARY.parent.mkdir(mode=0o700, exist_ok=True)
    SUMMARY.write_text(json.dumps({
        "period": f"{run.equity.index[0].date()} to {run.equity.index[-1].date()} (development, not the final test)",
        "yearly_after_tax_pct": round(((run.after_tax / run.capital) ** (1 / years) - 1) * 100, 1),
        "index_yearly_after_tax_pct": round((((value - tax) / settings.momentum.capital) ** (1 / years) - 1) * 100, 1),
        "worst_fall_pct": round(worst_fall(run.equity)[1], 1),
        "index_worst_fall_pct": round(worst_fall(fund_equity)[1], 1),
        "average_in_shares_pct": round(float((run.invested / run.equity).mean() * 100)),
        "sharpe": round(stats["sharpe"], 2),
        "completed_trades_a_year": round(run.completed_trades / years, 1),
    }, indent=2) + "\n")


def build_panel(series: dict[str, Series], index: pd.DataFrame, cut: date | None):
    """Opens and closes for every share on the index's trading days, cut before `cut` when given."""
    calendar = pd.DatetimeIndex(index["date"])
    opens = pd.DataFrame(index=calendar)
    closes = pd.DataFrame(index=calendar)
    for symbol, s in sorted(series.items()):
        candles = (_as_known_before(s.candles, s, cut) if cut else s.candles).set_index("date")
        opens[symbol] = candles["open"].reindex(calendar)
        closes[symbol] = candles["close"].reindex(calendar).ffill(limit=5)
    return opens, closes


def fund_curve(index: pd.DataFrame, first_day: date, settings: Settings) -> pd.Series:
    rows = index[index["date"] >= pd.Timestamp(first_day)]
    fee = (1 - settings.benchmark.index_fund_expense_pct / 100) ** ((rows["date"] - rows["date"].iloc[0]).dt.days / 365)
    return pd.Series((rows["close"] / rows["open"].iloc[0] * fee * settings.momentum.capital).to_numpy(),
                     index=pd.DatetimeIndex(rows["date"]))


def coverage_gaps(membership: Membership, closes: pd.DataFrame, start: date) -> dict[str, int]:
    """Members on month-ends from `start` that have no price that day, with how many month-ends each."""
    days = list(closes.index)
    gaps: Counter = Counter()
    for k in range(len(days) - 1):
        if days[k].month != days[k + 1].month and days[k].date() >= start:
            for symbol in membership.on(days[k].date()):
                if symbol not in closes.columns or math.isnan(closes[symbol].iloc[k]):
                    gaps[symbol] += 1
    return dict(gaps)


def final_test(again: bool, allow_gaps: set[str]) -> int:
    """The one final test: D with the risk pause, from the holdout start to the end of the data."""
    import json

    settings = load_settings()
    if FINAL_RECORD.exists() and not again:
        record = json.loads(FINAL_RECORD.read_text())
        print(f"The momentum final test already ran (data up to {record['data_through']}). Running it again after "
              "changing anything means the data is no longer untouched. Add --again only if you accept that.")
        return 1
    b = settings.backtest
    today = {w.symbol for w in load_watchlist()}
    membership = load_membership(today)
    store = Store()
    index = load_index(store).reset_index(drop=True)
    ever = membership.ever(settings.data.history_start, index["date"].iloc[-1].date())
    series, kept_gaps, no_data = load_universe(store, ever | today, load_actions())
    opens, closes = build_panel(series, index, None)
    gaps = coverage_gaps(membership, closes, b.holdout_start)
    blocking = {s: n for s, n in gaps.items() if s not in allow_gaps}
    if blocking:
        print("Some members of the untouched period have no prices, so the test would not see them:")
        for symbol, months in sorted(blocking.items()):
            print(f"  {symbol}: {months} month-ends")
        print("Fetch them first: python -m tradeguide.data fetch --former-members --for-final-test")
        print("Members with no Angel One data at all can be accepted with --allow-gap SYMBOL.")
        return 1
    ticks = {symbol: s.tick_size for symbol, s in series.items()}
    run = simulate(MANAGED, "history", opens, closes, index["close"].to_numpy(dtype=float), membership.on, ticks,
                   settings, b.holdout_start, pause=True)
    first_day = run.equity.index[0].date()
    fund_equity = fund_curve(index, first_day, settings)
    fund = index_fund(index, first_day, index["date"].iloc[-1].date() + pd.Timedelta(days=1),
                      settings.benchmark.index_fund_expense_pct)
    rule = pass_rule(run, fund_equity, settings)
    stats = statistics(run, fund_equity)
    fund_value, fund_tax = fund_after_tax(fund, settings.momentum.capital, settings)
    passed = all(ok for _, ok, _ in rule)
    lines = ["# Momentum D: the one final test", "",
             f"Untouched period: first trades {first_day}, data up to {run.equity.index[-1].date()}. "
             f"D with the risk pause, rules exactly as committed. {'PASS' if passed else 'FAIL'}.", ""]
    lines += [f"- {'pass' if ok else 'FAIL'}  {name}: {detail}" for name, ok, detail in rule]
    lines += ["", f"After tax: {rupees(run.after_tax)} against the index fund's {rupees(fund_value - fund_tax)} from "
              f"{rupees(settings.momentum.capital)}. Sharpe {stats['sharpe']:.2f}, Calmar {stats['calmar']:.2f}, "
              f"correlation with the Nifty 50 {stats['correlation']:.2f}. Risk pauses: "
              f"{', '.join(str(d) for d in run.pauses) or 'none'}.",
              f"Members accepted without data: {', '.join(sorted(allow_gaps & set(gaps))) or 'none'}."]
    _write("\n".join(lines), "momentum-final.md")
    FINAL_RECORD.write_text(json.dumps({"data_through": str(run.equity.index[-1].date()), "passed": {"momentum-D": passed},
                                        "after_tax": run.after_tax, "index_after_tax": fund_value - fund_tax}, indent=2) + "\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m tradeguide.backtest.momentum")
    parser.add_argument("--final", action="store_true", help="the one final test of D on the untouched period")
    parser.add_argument("--again", action="store_true", help="repeat the final test (it is then no longer untouched)")
    parser.add_argument("--allow-gap", action="append", default=[], metavar="SYMBOL",
                        help="accept a member with no Angel One data at all (for example HDFC)")
    args = parser.parse_args(argv)
    if not DB_PATH.exists():
        print("No Angel One data stored yet. Run: python -m tradeguide.data fetch")
        return 1
    if args.final:
        return final_test(args.again, set(args.allow_gap))
    settings = load_settings()
    b = settings.backtest
    today = {w.symbol for w in load_watchlist()}
    membership = load_membership(today)
    ever = membership.ever(settings.data.history_start, b.holdout_start)
    store = Store()
    series, kept_gaps, no_data = load_universe(store, ever | today, load_actions())
    index = load_index(store)
    index = index[index["date"] < pd.Timestamp(b.holdout_start)].reset_index(drop=True)
    opens, closes = build_panel(series, index, b.holdout_start)
    ticks = {symbol: s.tick_size for symbol, s in series.items()}
    index_close = index["close"].to_numpy(dtype=float)
    runs = {}
    history, today_list = membership.on, (lambda d: frozenset(today))
    for variant in (PLAIN, FILTERED, STEADY):
        runs[(variant, "history")] = simulate(variant, "history", opens, closes, index_close, history, ticks, settings, b.start)
    runs[(MANAGED, "history", "pause")] = simulate(MANAGED, "history", opens, closes, index_close, history, ticks,
                                                   settings, b.start, pause=True)
    runs[(MANAGED, "history")] = simulate(MANAGED, "history", opens, closes, index_close, history, ticks, settings, b.start)
    for variant in (HIGH, ABSOLUTE):
        runs[(variant, "history", "pause")] = simulate(variant, "history", opens, closes, index_close, history, ticks,
                                                       settings, b.start, pause=True)
    for variant in (PLAIN, FILTERED, STEADY):
        runs[(variant, "today")] = simulate(variant, "today", opens, closes, index_close, today_list, ticks, settings, b.start)
    for variant in (MANAGED, HIGH, ABSOLUTE):
        runs[(variant, "today", "pause")] = simulate(variant, "today", opens, closes, index_close, today_list, ticks,
                                                     settings, b.start, pause=True)
    first_day = runs[(PLAIN, "history")].equity.index[0].date()
    fund = index_fund(index, first_day, b.holdout_start, settings.benchmark.index_fund_expense_pct)
    fund_equity = fund_curve(index, first_day, settings)
    _write_summary(runs[(MANAGED, "history", "pause")], fund_equity, fund, settings)
    last_day = runs[(PLAIN, "history")].equity.index[-1].date()
    checks = membership_checks(membership, today, closes, index, b.start)
    text = render(runs, fund, fund_equity, settings, sorted(set(no_data) & ever), kept_gaps, membership, first_day,
                  last_day, checks)
    return _write(text, "momentum-development.md")


if __name__ == "__main__":
    sys.exit(main())
