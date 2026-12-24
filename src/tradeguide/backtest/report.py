"""Write a backtest result as a Markdown report.

The same inputs always give the same text: no clock times, everything sorted.
"""

from __future__ import annotations

from ..data.adjust import Adjustment
from ..data.history import Problem
from ..patterns import BREAKOUT, HAMMER
from ..risk import rupees
from ..settings import Settings
from .metrics import by_year
from .portfolio import ALREADY_HELD, DAILY_LIMIT, PAUSED
from .run import BacktestResult, RuleResult, pass_checks
from .simulate import Status

NAMES = {BREAKOUT: "Breakout", HAMMER: "Hammer", "both": "Both together"}

SURVIVORSHIP = (
    "**Survivorship bias.** The watchlist is today's Nifty 50. Using today's members on past data makes "
    "results look better than they were: shares that left the index after doing badly are missing, and "
    "shares that joined after doing well are included from their past."
)


def render(
    result: BacktestResult,
    settings: Settings,
    sample: bool,
    problems: list[Problem] = (),
    adjustments: list[Adjustment] = (),
    repaired: dict[str, tuple] | None = None,
) -> str:
    lines: list[str] = []
    add = lines.append
    r = result.rules
    end = f"before {result.end}" if result.end else "to the end of the data"
    add(f"# Backtest report: {result.label}")
    add("")
    if sample:
        add("**SAMPLE DATA: made-up prices, not real shares.**")
        add("")
    add(f"- Period: signals from {result.start}, {end}. Data up to {result.data_through or 'none'}.")
    add(f"- Shares tested: {len(result.shares)}. Left out: {len(problems)}.")
    add(f"- Fingerprint: `{result.fingerprint}`. The same fingerprint always gives this same report.")
    add("")
    add("## Read this first")
    add("")
    if not sample:
        add(f"- {SURVIVORSHIP}")
    add("- Past results do not promise future ones. A rule can pass here and still lose money.")
    add(
        "- Every trade pays Angel One's delivery charges (brokerage, STT, exchange and SEBI fees, IPFT, stamp duty, "
        f"DP charge, GST) and {settings.costs.slippage_pct:g}% slippage on each side, as set in "
        "config/settings.toml [costs]."
    )
    add(
        "- Prices are adjusted for splits and bonuses, listed at the end. Dividends are not counted. "
        "Tick sizes are today's."
    )
    if settings.risk.money_per_trade_is_placeholder:
        add(f"- Money per trade is a {rupees(settings.risk.money_per_trade)} placeholder for this backtest.")
    if result.final:
        add("- This is the one final test, on data untouched while the rules were set.")
    elif not sample:
        add(
            f"- This is the development period. It is NOT the pass test. The pass test runs once, on the "
            f"untouched data from {settings.backtest.holdout_start}."
        )
    add("")

    add("## Results by rule")
    add("")
    add(
        "Each rule is run on its own, with its own loss limits, so one rule cannot take the other's trades. "
        "\"Both together\" shares one set of limits."
    )
    add("")
    add("| | Breakout | Hammer | Both together |")
    add("| --- | ---: | ---: | ---: |")
    rows = [
        ("Signals that passed every rule", lambda x: len(x.outcomes)),
        ("Bought", lambda x: len(x.portfolio.taken)),
        ("Not bought: price never reached the trigger", lambda x: x.statuses[Status.EXPIRED]),
        ("Not bought: stop reached first (hammer)", lambda x: x.statuses[Status.CANCELLED]),
        ("Not bought: daily loss limit", lambda x: _skipped(x, DAILY_LIMIT)),
        ("Not bought: already holding the share", lambda x: _skipped(x, ALREADY_HELD)),
        ("Not bought: total-stop pause", lambda x: _skipped(x, PAUSED)),
        ("Left out: data ends before the trade", lambda x: x.statuses[Status.UNFINISHED]),
        ("Win rate", lambda x: f"{x.summary.win_rate * 100:.1f}%"),
        ("Net profit after all costs", lambda x: rupees(x.summary.net)),
        ("Charges paid", lambda x: rupees(x.summary.charges)),
        ("Average net per trade", lambda x: rupees(x.summary.average_net)),
        ("Average result in R (net ÷ risk at entry)", lambda x: f"{x.summary.average_r:+.2f}"),
        ("Profit factor (won ÷ lost)", lambda x: "no losses" if x.summary.profit_factor is None else f"{x.summary.profit_factor:.2f}"),
        ("Worst fall from a peak", lambda x: rupees(x.summary.max_drawdown)),
        ("Longest run of losing trades", lambda x: x.summary.longest_losing_streak),
        ("Total-stop pauses", lambda x: len(x.portfolio.pauses)),
        ("Most money in trades at once", lambda x: rupees(x.portfolio.peak_capital)),
    ]
    for label, value in rows:
        add(f"| {label} | {value(r[BREAKOUT])} | {value(r[HAMMER])} | {value(r['both'])} |")
    add("")

    add("## Pass test" if result.final else "## Pass test (preview only)")
    add("")
    for name in (BREAKOUT, HAMMER):
        index_fall = result.index.max_drawdown_pct if result.index else None
        checks = pass_checks(r[name].summary, r[name].portfolio.peak_capital, settings, index_fall)
        passed = all(c.passed for c in checks)
        if result.final:
            verdict = "PASS" if passed else "FAIL: this rule shows no buy signals"
        else:
            verdict = "would pass" if passed else "would fail"
        add(f"**{NAMES[name]}: {verdict}**")
        add("")
        for c in checks:
            add(f"- {'pass' if c.passed else 'FAIL'}  {c.name}: {c.detail}")
        add("")

    add("## By year")
    add("")
    years = sorted(
        set(_years(r[BREAKOUT])) | set(_years(r[HAMMER])) | set(result.index.yearly_change_pct if result.index else ())
    )
    add("| Year | Breakout trades | Breakout net | Hammer trades | Hammer net | Nifty 50 change |")
    add("| --- | ---: | ---: | ---: | ---: | ---: |")
    for year in years:
        b, h = _years(r[BREAKOUT]).get(year, (0, 0.0)), _years(r[HAMMER]).get(year, (0, 0.0))
        nifty = result.index.yearly_change_pct.get(year) if result.index else None
        add(
            f"| {year} | {b[0]} | {rupees(b[1])} | {h[0]} | {rupees(h[1])} | "
            f"{'' if nifty is None else f'{nifty:+.1f}%'} |"
        )
    add("")
    add("A year in which the Nifty 50 fell shows how the rules did in a falling market.")
    add("")

    add("## Holding the Nifty 50 index instead")
    add("")
    i = result.index
    if i is None:
        add("No Nifty 50 index data for this run.")
    else:
        both = r["both"]
        capital = both.portfolio.peak_capital
        add(
            f"Buying the Nifty 50 at {i.bought_at:,.2f} on {i.first_day} and holding to {i.last_day} "
            f"(close {i.final_close:,.2f}) returns {i.return_pct:+.1f}%, with a worst fall of {i.max_drawdown_pct:.1f}%. "
            "This is the price index without dividends, so an index fund would have done somewhat better, less its fee."
        )
        if capital:
            add("")
            add(
                f"The most money both rules had in trades at once was {rupees(capital)}. The same amount in the "
                f"index would have made {rupees(capital * i.return_pct / 100)}; the rules made {rupees(both.summary.net)} "
                "after costs."
            )
    add("")

    add("## How trades ended")
    add("")
    reasons = sorted(set(r[BREAKOUT].summary.exits) | set(r[HAMMER].summary.exits))
    add("| Exit | Breakout | Hammer |")
    add("| --- | ---: | ---: |")
    for reason in reasons:
        add(f"| {reason} | {r[BREAKOUT].summary.exits.get(reason, 0)} | {r[HAMMER].summary.exits.get(reason, 0)} |")
    add("")

    if any(rr.portfolio.pauses for rr in r.values()):
        add("## Total-stop pauses")
        add("")
        add(
            f"Each date below is when net losses since the last pause reached {rupees(settings.risk.total_loss_stop)}. "
            "Live, everything stops until you review. Here the backtest carries on the next day."
        )
        add("")
        for name in (BREAKOUT, HAMMER, "both"):
            if r[name].portfolio.pauses:
                add(f"- {NAMES[name]}: {', '.join(str(d) for d in r[name].portfolio.pauses)}")
        add("")

    add("## Price adjustments")
    add("")
    if adjustments:
        add("Check each detected one against the company's announcement. Correct it in config/corporate_actions.csv.")
        add("")
        add("| Share | Ex-date | Factor | Source | What |")
        add("| --- | --- | ---: | --- | --- |")
        for a in sorted(adjustments, key=lambda a: (a.symbol, a.ex_date)):
            add(f"| {a.symbol} | {a.ex_date} | {a.factor:.4f} | {a.source} | {a.note} |")
    else:
        add("None.")
    add("")

    repairs = sorted((symbol, d) for symbol, days in (repaired or {}).items() for d in days)
    if repairs:
        add("## Small data fixes")
        add("")
        add("On these days the high was just below the body or the low just above it (within 0.1%), "
            "a rounding slip in the data. The high or low was moved onto the body.")
        add("")
        add(", ".join(f"{symbol} {d}" for symbol, d in repairs))
        add("")

    if problems:
        add("## Shares left out")
        add("")
        for p in problems:
            add(f"- {p.symbol}: {p.reason}")
        add("")
    return "\n".join(lines)


def _skipped(rule: RuleResult, reason: str) -> int:
    return sum(1 for s in rule.portfolio.skipped if s.reason == reason)


def _years(rule: RuleResult) -> dict[int, tuple[int, float]]:
    return by_year(list(rule.portfolio.taken))
