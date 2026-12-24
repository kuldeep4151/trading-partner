"""Development-period study: where the losses come from, the effect of a
Nifty 50 trend filter, and a comparison with an index fund after costs and tax.

    python -m tradeguide.backtest.study

Reads only candles before the holdout start. Changes no rule and tunes nothing:
every figure comes from the settings as they stand.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

import pandas as pd

from ..data.adjust import load_actions
from ..data.history import load_history, load_index
from ..data.store import DB_PATH, Store
from ..data.watchlist import load_watchlist
from ..indicators import sma
from ..patterns import BREAKOUT, HAMMER, Signal
from ..risk import rupees
from ..settings import Settings, load_settings
from .__main__ import REPORTS_DIR, _write
from .report import SURVIVORSHIP
from .run import BacktestResult, RuleResult, run_backtest
from .simulate import Trade
from .tax import financial_year, tax_by_year, trades_tax

NAMES = {BREAKOUT: "Breakout", HAMMER: "Hammer"}


@dataclass(frozen=True)
class IndexFund:
    first_day: date
    last_day: date
    growth: float  # value at the end per rupee put in, after the fund's fee
    max_drawdown_pct: float
    yearly_pct: dict[int, float]


def index_fund(index: pd.DataFrame, start: date, end: date, expense_pct: float) -> IndexFund:
    """Put money into a Nifty 50 fund at the first open on or after start; hold to the last close before end.

    The fund's yearly fee is taken out day by day. The index is the price index,
    so dividends are left out.
    """
    rows = index[(index["date"] >= pd.Timestamp(start)) & (index["date"] < pd.Timestamp(end))].reset_index(drop=True)
    days = (rows["date"] - rows["date"].iloc[0]).dt.days.to_numpy()
    fee = (1 - expense_pct / 100) ** (days / 365)
    values = rows["close"].to_numpy(dtype=float) / float(rows["open"].iloc[0]) * fee
    peaks = pd.Series(values).cummax().to_numpy()
    yearly, previous = {}, 1.0
    for year, group in pd.Series(values, index=rows["date"]).groupby(rows["date"].dt.year.to_numpy()):
        yearly[int(year)] = round((group.iloc[-1] / previous - 1) * 100, 1)
        previous = group.iloc[-1]
    return IndexFund(
        rows["date"].iloc[0].date(),
        rows["date"].iloc[-1].date(),
        float(values[-1]),
        round(float(((peaks - values) / peaks).max() * 100), 1),
        yearly,
    )


def trend_filter(index: pd.DataFrame, days: int):
    """Allow a signal only if the Nifty 50 closed above its `days`-day average on the signal day."""
    above = index["close"] > sma(index["close"], days)
    allowed = set(index.loc[above, "date"])
    return lambda signal: signal.signal_date in allowed


def render_study(
    plain: BacktestResult,
    filtered: BacktestResult,
    fund: IndexFund,
    settings: Settings,
    days: int,
) -> str:
    lines: list[str] = []
    add = lines.append
    t = settings.tax
    add("# Development study: where the losses come from")
    add("")
    add(
        f"Signals from {plain.start}, before {plain.end}; data up to {plain.data_through}. "
        f"{len(plain.shares)} shares. Development period only: the final test has not been run. "
        "No rule was changed or tuned for this study."
    )
    add("")
    add("## Survivorship bias")
    add("")
    add(f"- {SURVIVORSHIP}")
    add(
        "- For example, Bajaj Finance joined the Nifty 50 in Sep 2017, Nestle India in Sep 2019, HDFC Life and "
        "SBI Life in 2020, Apollo Hospitals and Adani Enterprises in 2022. Shares removed after falling, such as "
        "Yes Bank (Mar 2020), are not in the test at all (dates from Wikipedia's NIFTY 50 change list)."
    )
    add(
        "- The index fund below uses the real Nifty 50 as it stood each day, so it carries no such bias. "
        "The comparison is therefore tilted in the rules' favour, and they still lose."
    )
    add("")

    add("## Compared with holding the Nifty 50, after costs and tax")
    add("")
    add(
        "Each rule is measured on the most money it had in trades at once. The index fund row puts that same "
        f"money into a Nifty 50 fund (fee {settings.benchmark.index_fund_expense_pct:g}% a year, dividends not counted) "
        f"from {fund.first_day} to {fund.last_day}, sold at the end."
    )
    add("")
    add(
        f"Tax uses today's rules for every year: {t.stcg_pct:g}% on short-term gains, {t.ltcg_pct:g}% on long-term "
        f"gains above {rupees(t.ltcg_exemption)} a year, plus {t.cess_pct:g}% cess, losses carried forward "
        f"{t.loss_carry_years} years. Surcharge is not modelled."
    )
    add("")
    add("| Strategy | Money used | Net after costs | Tax | After tax | Return on money used | Worst fall |")
    add("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for name in (BREAKOUT, HAMMER):
        for label, result in ((NAMES[name], plain), (f"{NAMES[name]} + {days}-day filter", filtered)):
            add(_rule_row(label, result.rules[name], settings))
        add(_fund_row(f"Index fund, same money as {NAMES[name]}", plain.rules[name].portfolio.peak_capital, fund, settings))
    add("")
    add(
        f"The index fund's worst fall was {fund.max_drawdown_pct:.1f}% of its value. A rule's worst fall is "
        "shown as a share of the money it used; it is a fall in profit, so it can exceed 100%."
    )
    add("")

    add(f"## With and without the Nifty 50 {days}-day filter")
    add("")
    add(
        f"With the filter, a signal is acted on only if the Nifty 50 closed above its {days}-day average on the "
        "signal day. Everything else is unchanged."
    )
    add("")
    add("| | Breakout | Breakout + filter | Hammer | Hammer + filter |")
    add("| --- | ---: | ---: | ---: | ---: |")
    cols = [plain.rules[BREAKOUT], filtered.rules[BREAKOUT], plain.rules[HAMMER], filtered.rules[HAMMER]]
    for label, value in (
        ("Trades", lambda r: r.summary.trades),
        ("Win rate", lambda r: f"{r.summary.win_rate * 100:.1f}%"),
        ("Before costs", lambda r: rupees(r.summary.gross)),
        ("Charges", lambda r: rupees(r.summary.charges)),
        ("Net after costs", lambda r: rupees(r.summary.net)),
        ("Average R", lambda r: f"{r.summary.average_r:+.2f}"),
        ("Worst fall", lambda r: rupees(r.summary.max_drawdown)),
        ("Total-stop pauses", lambda r: len(r.portfolio.pauses)),
    ):
        add(f"| {label} | " + " | ".join(str(value(c)) for c in cols) + " |")
    add("")

    for name in (BREAKOUT, HAMMER):
        trades = list(plain.rules[name].portfolio.taken)
        add(f"## {NAMES[name]}: losses by exit type (no filter)")
        add("")
        add("| Exit | Trades | Before costs | Charges | Net | Average net |")
        add("| --- | ---: | ---: | ---: | ---: | ---: |")
        for key, group in _group(trades, lambda tr: str(tr.exit_reason)):
            add(f"| {key} | {len(group)} | " + _money(group) + " |")
        add("")
        add(f"## {NAMES[name]}: by year (no filter)")
        add("")
        add("| Year | Trades | Win rate | Before costs | Charges | Net | Nifty 50 fund |")
        add("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
        for key, group in _group(trades, lambda tr: tr.exit_date.year):
            wins = sum(1 for tr in group if tr.net_pnl > 0) / len(group) * 100
            gross, charges, net = _sums(group)
            nifty = fund.yearly_pct.get(key)
            add(
                f"| {key} | {len(group)} | {wins:.0f}% | {rupees(gross)} | {rupees(charges)} | {rupees(net)} | "
                f"{'' if nifty is None else f'{nifty:+.1f}%'} |"
            )
        add("")
        add(f"## {NAMES[name]}: by stock (no filter), worst first")
        add("")
        add("| Stock | Trades | Win rate | Before costs | Charges | Net |")
        add("| --- | ---: | ---: | ---: | ---: | ---: |")
        by_stock = sorted(_group(trades, lambda tr: tr.symbol), key=lambda kv: (_sums(kv[1])[2], kv[0]))
        for key, group in by_stock:
            wins = sum(1 for tr in group if tr.net_pnl > 0) / len(group) * 100
            gross, charges, net = _sums(group)
            add(f"| {key} | {len(group)} | {wins:.0f}% | {rupees(gross)} | {rupees(charges)} | {rupees(net)} |")
        losing = sum(1 for _, g in by_stock if _sums(g)[2] < 0)
        add("")
        add(f"{losing} of {len(by_stock)} stocks lost money after costs.")
        add("")
    return "\n".join(lines)


def _rule_row(label: str, rule: RuleResult, settings: Settings) -> str:
    capital = rule.portfolio.peak_capital
    net = rule.summary.net
    tax = trades_tax(list(rule.portfolio.taken), settings.tax)
    after = net - tax
    pct = after / capital * 100 if capital else 0.0
    fall = rule.summary.max_drawdown
    fall_pct = fall / capital * 100 if capital else 0.0
    return (
        f"| {label} | {rupees(capital)} | {rupees(net)} | {rupees(tax)} | {rupees(after)} | {pct:+.1f}% | "
        f"{rupees(fall)} ({fall_pct:.0f}%) |"
    )


def _fund_row(label: str, capital: float, fund: IndexFund, settings: Settings) -> str:
    gain = capital * (fund.growth - 1)
    tax = sum(y.tax for y in tax_by_year({financial_year(fund.last_day): (0.0, gain)}, settings.tax))
    after = gain - tax
    fall = capital * fund.max_drawdown_pct / 100
    return (
        f"| {label} | {rupees(capital)} | {rupees(gain)} | {rupees(tax)} | {rupees(after)} | "
        f"{after / capital * 100:+.1f}% | {rupees(fall)} ({fund.max_drawdown_pct:.0f}%) |"
    )


def _group(trades: list[Trade], key) -> list[tuple]:
    groups: dict = defaultdict(list)
    for trade in trades:
        groups[key(trade)].append(trade)
    return sorted(groups.items())


def _sums(trades: list[Trade]) -> tuple[float, float, float]:
    return (
        round(sum(t.gross_pnl for t in trades), 2),
        round(sum(t.charges.total for t in trades), 2),
        round(sum(t.net_pnl for t in trades), 2),
    )


def _money(trades: list[Trade]) -> str:
    gross, charges, net = _sums(trades)
    return f"{rupees(gross)} | {rupees(charges)} | {rupees(net)} | {rupees(net / len(trades))}"


def main() -> int:
    settings = load_settings()
    if not DB_PATH.exists():
        print("No Angel One data stored yet. Run: python -m tradeguide.data fetch")
        return 1
    store = Store()
    series, problems = load_history(store, [w.symbol for w in load_watchlist()], load_actions())
    index = load_index(store)
    b = settings.backtest
    index_dev = index[index["date"] < pd.Timestamp(b.holdout_start)]
    days = settings.benchmark.trend_filter_days
    plain = run_backtest(series, settings, b.start, b.holdout_start, index_dev, "Development period")
    filtered = run_backtest(
        series, settings, b.start, b.holdout_start, index_dev, "Development period, trend filter",
        allow=trend_filter(index_dev, days),
    )
    fund = index_fund(index_dev, b.start, b.holdout_start, settings.benchmark.index_fund_expense_pct)
    return _write(render_study(plain, filtered, fund, settings, days), "study-development.md")


if __name__ == "__main__":
    sys.exit(main())
