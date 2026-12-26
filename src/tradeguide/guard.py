"""Guardrails: the checks for a trade idea that is not on the Today screen (docs/decisions.md, 2026-12-26).

Every check is shown with its reason, and any failure means "Don't trade". The
checks reuse the existing loss limits and charge estimates; they never change a
price, quantity or stop, and nothing here can place an order. They act on the
screens only: the backtests do not use them.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .backtest.costs import round_trip_charges
from .invest import Plan, cap_check, emergency_check
from .risk import check_new_trade, rupees, shares_for_risk
from .settings import Settings

SOURCES = {
    "app": "A buy on this app's Today screen",
    "own": "My own idea",
    "tip": "A tip (a friend, TV, YouTube, Telegram, a website)",
    "fno": "Futures or options (F&O)",
    "intraday": "Intraday: buy and sell the same day",
}
SOURCE_FAILS = {
    "tip": "A tip has no tested rule behind it and no stop chosen for your money. This app judges only rules it "
           "has tested.",
    "fno": "SEBI found that about 93% of individual F&O traders lost money over FY22–FY24. F&O is outside this app.",
    "intraday": "SEBI found that 71% of individual intraday traders in the equity cash segment lost money in "
                "FY2022-23. Intraday is outside this app.",
}
NO_TESTED_RULE = ("No tested rule supports it. Every rule tested so far did worse than a Nifty 50 index fund after "
                  "costs and tax.")

PASS, FAIL, WARN = "pass", "fail", "warn"


class IdeaError(ValueError):
    """A field of the trade idea is missing or not a number. The message is shown to you."""


@dataclass(frozen=True)
class Idea:
    symbol: str
    source: str
    buy_price: float
    stop: float  # 0 when you left it empty
    quantity: int


@dataclass(frozen=True)
class Check:
    name: str
    result: str  # pass, fail or warn
    detail: str


@dataclass(frozen=True)
class Account:
    """What the checks need to know about you right now."""

    plan: Plan | None
    losses_today: float
    open_risks: tuple[float, ...]
    losses_since_review: float  # what the ₹2,000 total stop measures
    loss_streak: int
    money_in_trades: float  # open trades at their buy prices


@dataclass(frozen=True)
class Verdict:
    title: str
    summary: str
    allowed: bool  # no check failed; even then the app never says "buy"
    checks: tuple[Check, ...]
    money: float
    loss_at_stop: float | None
    charges: float | None
    max_quantity: int | None  # the most shares the risk per trade allows at this stop


def idea_from_form(values: dict) -> Idea:
    symbol = str(values.get("symbol") or "").strip().upper()
    if not symbol:
        raise IdeaError("Enter the share's NSE symbol, for example RELIANCE.")
    source = str(values.get("source") or "")
    if source not in SOURCES:
        raise IdeaError("Choose where the idea came from.")
    try:
        buy = float(values.get("buy_price"))
        stop = float(values.get("stop") or 0)
        quantity = float(values.get("quantity"))
    except (TypeError, ValueError):
        raise IdeaError("Enter the buy price, the stop-loss and the quantity as numbers.") from None
    if not math.isfinite(buy) or buy <= 0:
        raise IdeaError("The buy price must be above ₹0.")
    if not math.isfinite(stop) or stop < 0:
        raise IdeaError("The stop-loss cannot be negative. Leave it empty if you have none.")
    if not quantity.is_integer() or quantity < 1:
        raise IdeaError("The quantity must be a whole number of shares, at least 1.")
    return Idea(symbol, source, round(buy, 2), round(stop, 2), int(quantity))


def check_idea(idea: Idea, account: Account, settings: Settings, watchlist: set[str], app_buys: set[str]) -> Verdict:
    """Every check on a trade idea. `app_buys` are the shares the Today screen shows a buy for now."""
    risk, guard = settings.risk, settings.guard
    money = round(idea.quantity * idea.buy_price, 2)
    stop_ok = 0 < idea.stop < idea.buy_price
    loss = round(idea.quantity * (idea.buy_price - idea.stop), 2) if stop_ok else None
    checks: list[Check] = []

    def add(name: str, ok: bool, detail: str, warn: bool = False) -> None:
        checks.append(Check(name, WARN if warn else PASS if ok else FAIL, detail))

    add("Emergency fund", *emergency_check(account.plan, settings.invest))
    if idea.source in SOURCE_FAILS:
        add("Source", False, SOURCE_FAILS[idea.source])
    else:
        add("Source", True, SOURCES[idea.source] + ".")
    if idea.source == "app" and idea.symbol in app_buys:
        add("Tested rule", True, f"The Today screen shows a buy for {idea.symbol}, from a rule that passed its tests.")
    elif idea.source == "app":
        add("Tested rule", False, f"The Today screen shows no buy for {idea.symbol} now. " + NO_TESTED_RULE, warn=True)
    else:
        add("Tested rule", False, NO_TESTED_RULE, warn=True)
    if not watchlist:
        add("Large share", False, "The Nifty 50 list (config/nifty50.csv) is missing, so the share cannot be checked.")
    elif idea.symbol in watchlist:
        add("Large share", True, f"{idea.symbol} is in the Nifty 50.")
    else:
        add("Large share", False, f"{idea.symbol} is not in the Nifty 50 list. This app covers large shares only.")

    max_quantity = None
    charges = None
    if idea.stop <= 0:
        add("Stop-loss", False, "No stop-loss. Every trade needs one, placed as soon as the buy fills.")
    elif not stop_ok:
        add("Stop-loss", False, f"The stop-loss ({rupees(idea.stop)}) must be below the buy price ({rupees(idea.buy_price)}).")
    else:
        add("Stop-loss", True, f"{rupees(idea.stop)}, {(1 - idea.stop / idea.buy_price) * 100:.1f}% below the buy price.")
    if loss is None:
        for name in ("Loss at the stop", "Daily and total limits", "Charges"):
            add(name, False, "Needs a stop-loss below the buy price.")
    else:
        max_quantity = shares_for_risk(risk.risk_per_trade, idea.buy_price, idea.stop)
        if loss <= risk.risk_per_trade:
            add("Loss at the stop", True, f"{rupees(loss)} before charges, within {rupees(risk.risk_per_trade)}.")
        else:
            add("Loss at the stop", False, f"{rupees(loss)} before charges, over {rupees(risk.risk_per_trade)}. "
                                           f"At this stop, at most {max_quantity} shares.")
        limit = check_new_trade(loss, account.losses_today, account.open_risks, account.losses_since_review, risk)
        add("Daily and total limits", limit.allowed, limit.reason)
        charges = round_trip_charges(money, idea.quantity * idea.stop, settings.costs).total
        share = charges / loss * 100
        if share > guard.max_charges_to_risk_pct:
            add("Charges", False, f"About {rupees(charges)}, {share:.1f}% of the {rupees(loss)} at risk (the limit is "
                                  f"{guard.max_charges_to_risk_pct:g}%). The price must move further just to cover them.")
        else:
            add("Charges", True, f"About {rupees(charges)}, {share:.1f}% of the loss at the stop.")
    add("Losing streak", account.loss_streak < guard.loss_streak_pause, streak_detail(account.loss_streak, guard.loss_streak_pause))
    add("Trading money cap", *cap_check(account.plan, settings.invest, account.money_in_trades, money))

    failed = [c.name for c in checks if c.result == FAIL]
    if failed:
        title = "Don't trade"
        summary = f"{len(failed)} {'check' if len(failed) == 1 else 'checks'} failed: {', '.join(failed)}."
    elif idea.source == "app" and idea.symbol in app_buys:
        title = "Matches a buy on the Today screen"
        summary = "Follow its steps there: a limit order at most at its highest price, then the stop-loss at once."
    else:
        title = "Within your limits, but no tested rule supports it"
        summary = ("Every rule tested so far did worse than a Nifty 50 index fund after costs and tax. If you trade "
                   "it anyway, place the stop-loss at once and record the trade.")
    return Verdict(title, summary, not failed, tuple(checks), money, loss, charges, max_quantity)


def streak_detail(streak: int, pause_at: int) -> str:
    if streak >= pause_at:
        return (f"Your last {streak} trades were losses. Review them first: on the Today screen, "
                "“I've reviewed my losses”.")
    return f"{streak} losing {'trade' if streak == 1 else 'trades'} in a row; trading pauses at {pause_at}."


def account_block(account: Account, settings: Settings, new_money: float) -> str | None:
    """Why your plan or a pause blocks one of the app's own buys, or None. Checked after the loss limits."""
    ok, detail = emergency_check(account.plan, settings.invest)
    if not ok:
        return detail
    if account.loss_streak >= settings.guard.loss_streak_pause:
        return streak_detail(account.loss_streak, settings.guard.loss_streak_pause)
    ok, detail = cap_check(account.plan, settings.invest, account.money_in_trades, new_money)
    return None if ok else detail
