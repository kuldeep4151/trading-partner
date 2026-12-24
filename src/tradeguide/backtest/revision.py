"""Backtest the pre-registered swing-rule revisions on the development period.

    python -m tradeguide.backtest.revision

Revisions (docs/decisions.md, pre-registered 2026-12-24): A, a charges filter;
B, a 3R target with a 20-day limit; C, both together (the main revised
version). Signals 2012-01-01 to 2022-12-31 only; the untouched period is not read.
"""

from __future__ import annotations

import sys
from datetime import date

import pandas as pd

from ..data.adjust import load_actions
from ..data.history import Series, load_history, load_index
from ..data.store import DB_PATH, Store
from ..data.watchlist import load_watchlist
from ..patterns import BREAKOUT, HAMMER
from ..revision import effective, with_revisions
from ..risk import rupees
from ..settings import Settings, load_settings
from .__main__ import _write
from .metrics import by_year, summarize
from .report import SURVIVORSHIP
from .run import BacktestResult, pass_checks, run_backtest
from .study import IndexFund, index_fund
from .tax import financial_year, tax_by_year, trades_tax

NAMES = {BREAKOUT: "Breakout", HAMMER: "Hammer"}
VARIANTS = (
    ("Original rules", False, False),
    ("A: charges filter", True, False),
    ("B: 3R target, 20 days", False, True),
    ("C: A and B (main revised version)", True, True),
)


def run_variants(
    series: dict[str, Series], settings: Settings, start: date, end: date, index: pd.DataFrame
) -> list[tuple[str, Settings, BacktestResult]]:
    out = []
    for label, charges, longer in VARIANTS:
        variant = with_revisions(settings, charges, longer)
        out.append((label, variant, run_backtest(series, variant, start, end, index, label)))
    return out


def render(results: list[tuple[str, Settings, BacktestResult]], fund: IndexFund, settings: Settings) -> str:
    lines: list[str] = []
    add = lines.append
    first = results[0][2]
    r = settings.revision
    add("# Swing-rule revisions: development backtest")
    add("")
    add(
        f"Signals from {first.start}, before {first.end}; data up to {first.data_through}. {len(first.shares)} shares. "
        "Development period only: the final test has not been run. The revisions were fixed and committed "
        "before this run (docs/decisions.md)."
    )
    add("")
    add(f"- {SURVIVORSHIP}")
    add(
        f"- A: skip a signal whose estimated round-trip charges exceed {r.max_charges_to_risk_pct:g}% of its planned loss. "
        f"B: target {r.target_risk_multiple:g}× the risk and a {r.max_holding_days}-day limit, instead of "
        f"{settings.exit.target_risk_multiple:g}× and {settings.exit.max_holding_days} days. C: both."
    )
    add(
        f"- Money per trade is the {rupees(settings.risk.money_per_trade)} backtest placeholder. Tax uses today's rules "
        "for every year."
    )
    add("")
    for name in (BREAKOUT, HAMMER):
        add(f"## {NAMES[name]}")
        add("")
        add("| Version | Trades | Win rate | Before costs | Charges | Net after costs | Tax | After tax | Money used | Worst fall |")
        add("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
        for label, _, result in results:
            add(_row(label, result, name, settings))
        main_capital = results[-1][2].rules[name].portfolio.peak_capital
        add(_fund_row(fund, main_capital, settings))
        add("")
        add("**Pass-test preview** (at least 100 trades, profit after all costs, worst fall within "
            f"{settings.backtest.max_drawdown_pct:g}% of the most money in trades at once):")
        add("")
        for label, _, result in results:
            rule = result.rules[name]
            checks = pass_checks(rule.summary, rule.portfolio.peak_capital, settings)
            verdict = "would pass" if all(c.passed for c in checks) else "would fail"
            failed = [c.name for c in checks if not c.passed]
            add(f"- {label}: {verdict}" + (f" ({', '.join(failed)})" if failed else ""))
        add("")
        add(f"### {NAMES[name]}: net after costs by year (year the trade was sold)")
        add("")
        years = sorted({y for _, _, res in results for y in by_year(list(res.rules[name].portfolio.taken))})
        add("| Year | " + " | ".join(label.split(":")[0] for label, _, _ in results) + " | Nifty 50 fund |")
        add("| --- |" + " ---: |" * (len(results) + 1))
        for y in years:
            cells = []
            for _, _, res in results:
                count, net = by_year(list(res.rules[name].portfolio.taken)).get(y, (0, 0.0))
                cells.append(f"{rupees(net)} ({count})")
            nifty = fund.yearly_pct.get(y)
            add(f"| {y} | " + " | ".join(cells) + f" | {'' if nifty is None else f'{nifty:+.1f}%'} |")
        add("")
        add("Each cell: net after costs (trades).")
        add("")
    add("## How trades ended, main revised version (C)")
    add("")
    main = results[-1][2]
    reasons = sorted(set(main.rules[BREAKOUT].summary.exits) | set(main.rules[HAMMER].summary.exits))
    add("| Exit | Breakout | Hammer |")
    add("| --- | ---: | ---: |")
    for reason in reasons:
        add(f"| {reason} | {main.rules[BREAKOUT].summary.exits.get(reason, 0)} | {main.rules[HAMMER].summary.exits.get(reason, 0)} |")
    add("")
    add(
        "Signals that passed every rule (A adds the charges check): "
        + "; ".join(
            f"{label.split(':')[0]} breakout {len(res.rules[BREAKOUT].outcomes)}, hammer {len(res.rules[HAMMER].outcomes)}"
            for label, _, res in results
        )
        + "."
    )
    add("")
    return "\n".join(lines)


def _row(label: str, result: BacktestResult, name: str, settings: Settings) -> str:
    rule = result.rules[name]
    s = rule.summary
    trades = list(rule.portfolio.taken)
    tax = trades_tax(trades, settings.tax)
    capital = rule.portfolio.peak_capital
    fall_pct = f" ({s.max_drawdown / capital * 100:.0f}%)" if capital else ""
    return (
        f"| {label} | {s.trades} | {s.win_rate * 100:.1f}% | {rupees(s.gross)} | {rupees(s.charges)} | {rupees(s.net)} | "
        f"{rupees(tax)} | {rupees(s.net - tax)} | {rupees(capital)} | {rupees(s.max_drawdown)}{fall_pct} |"
    )


def _fund_row(fund: IndexFund, capital: float, settings: Settings) -> str:
    gain = capital * (fund.growth - 1)
    tax = sum(y.tax for y in tax_by_year({financial_year(fund.last_day): (0.0, gain)}, settings.tax))
    return (
        f"| Nifty 50 index fund, same money as C ({fund.first_day} to {fund.last_day}) | | | | | {rupees(gain)} | "
        f"{rupees(tax)} | {rupees(gain - tax)} | {rupees(capital)} | {rupees(capital * fund.max_drawdown_pct / 100)} "
        f"({fund.max_drawdown_pct:.0f}%) |"
    )


def main() -> int:
    settings = load_settings()
    if not DB_PATH.exists():
        print("No Angel One data stored yet. Run: python -m tradeguide.data fetch")
        return 1
    store = Store()
    series, _ = load_history(store, [w.symbol for w in load_watchlist()], load_actions())
    b = settings.backtest
    index = load_index(store)
    index = index[index["date"] < pd.Timestamp(b.holdout_start)].reset_index(drop=True)
    results = run_variants(series, settings, b.start, b.holdout_start, index)
    fund = index_fund(index, b.start, b.holdout_start, settings.benchmark.index_fund_expense_pct)
    return _write(render(results, fund, effective(settings)), "revision-development.md")


if __name__ == "__main__":
    sys.exit(main())
