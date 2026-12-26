"""What the screens show, worked out from the engine, the journal and the prices.

One instruction at a time, in this order:

1. Stale prices in market hours: "Wait. Don't trade." and no buys.
2. The app's holdings differ from Angel One's: ask before any advice.
3. Sells (stop, target, time limit), before
4. your monthly SIP when it is due, before
5. Buys the engine allows now, within the loss limits and your plan.
6. Otherwise "Nothing to do now".

A SIP does not depend on share prices, so when prices are stale or holdings differ
it comes first and that warning next (docs/decisions.md, 2026-12-26).

A buy is shown only for a rule that passed its final test (reports/final-test.json),
or in the sample session, which is labelled as such. Outside the sample session no
buy is shown while money per trade is still a placeholder. A buy is also blocked
when there is no plan, the emergency fund is short, the losing-streak pause is on
or the trading money cap would be exceeded.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
import math
from datetime import date, datetime
from typing import Callable

import numpy as np
import pandas as pd

from .. import review
from ..backtest.costs import round_trip_charges
from ..engine import EntryStatus, entry_for_price
from ..guard import SOURCES, Account, IdeaError, account_block, check_idea, idea_from_form, streak_detail
from ..invest import (
    PlanError,
    emergency_check,
    emergency_target,
    invested_total,
    month_key,
    next_sip_date,
    plan_from_form,
    sip_due,
    sip_streak,
    trading_cap,
)
from ..levels import resistance_levels, support_levels
from ..patterns import Signal
from ..risk import check_new_trade, is_paused, round_to_tick, rupees, target_price
from ..settings import PROJECT_ROOT, Settings
from . import lessons, text
from .journal import BOUGHT, CANCELLED, EXPIRED, SKIPPED, Holding, Journal
from .plan_store import PlanStore
from .prices import BrokerHoldings, PriceSource, market_open, stale_seconds

FINAL_RECORD = PROJECT_ROOT / "reports" / "final-test.json"
DEV_REPORT = PROJECT_ROOT / "reports" / "backtest-development.md"


class ActionError(ValueError):
    """A request the rules do not allow. The message is shown to you."""


@dataclass
class Setup:
    signal: Signal
    candles: pd.DataFrame  # daily candles up to the signal day
    day_number: int  # trading days after the signal day; 1 = the first day it may trigger

    @property
    def id(self) -> str:
        return signal_id(self.signal)


def signal_id(signal: Signal) -> str:
    return f"{signal.symbol}|{signal.pattern}|{signal.signal_date.date()}"


@dataclass
class App:
    settings: Settings
    sample: bool
    setups: list[Setup]
    watchlist: list[dict]  # {"symbol", "last_close", "date"}
    data_time: str
    journal: Journal
    prices: PriceSource
    broker: BrokerHoldings
    clock: Callable[[], datetime]
    passed_rules: set[str] = field(default_factory=set)
    always_open: bool = False  # the sample market never closes, so every path can be tried
    candles_by_symbol: dict[str, pd.DataFrame] = field(default_factory=dict)  # for the chart of watched shares
    plan_store: PlanStore | None = None  # your plan; without one, trades are blocked until you fill it in
    index_closes: Callable[[], pd.Series | None] | None = None  # Nifty 50 closes by day, for the monthly review

    # --- the simple view ---------------------------------------------------

    def state(self) -> dict:
        now = self.clock()
        holdings = self.journal.holdings()
        symbols = sorted({w["symbol"] for w in self.watchlist} | {h.symbol for h in holdings})
        quotes = {s: self.prices.latest(s) for s in symbols}
        open_now = self.always_open or market_open(now)
        seconds = stale_seconds(list(quotes.values()), now)
        stale = open_now and (seconds is None or seconds > 60)

        # Each note has a tone for the screens: "sample" (the banner), "info" or "warn".
        notes = []
        if self.sample:
            notes.append({"tone": "sample", "text": text.SAMPLE_NOTICE})
        elif not self.passed_rules:
            notes.append({"tone": "info", "text": text.NOT_PASSED})
        if not self.sample and self.settings.risk.money_per_trade_is_placeholder:
            notes.append({"tone": "info", "text": text.PLACEHOLDER})

        mismatch = self._mismatch(holdings)
        if self.broker.holdings() is None:
            notes.append({"tone": "warn", "text": text.HOLDINGS_NOT_READ})

        account = self._account(holdings, now)
        sells = [] if stale else self._sells(holdings, quotes, now)
        buys, upcoming, blocked = ([], [], []) if stale else self._buys(holdings, quotes, now, account)
        sip = self._sip(now)

        if stale:
            queue = sip + [dict(kind="wait", **text.WAIT, why=text.wait_why(seconds))]
        elif mismatch:
            queue = sip + [dict(kind="holdings", **text.HOLDINGS, why=mismatch,
                                button={"label": "I've checked: the app is right", "action": "holdings_ok"})]
        else:
            queue = sells + sip + buys
        instruction = queue[0] if queue else dict(kind="nothing", **text.NOTHING, why=[])
        instruction = {**instruction, "learn": lessons.link(lessons.FOR_INSTRUCTION.get(instruction["kind"]))}
        return {
            "mode": "SAMPLE DATA" if self.sample else "LIVE",
            "data_time": self.data_time,
            "now": now.isoformat(timespec="seconds"),
            "market_open": open_now,
            "notes": notes,
            "instruction": instruction,
            "waiting": max(0, len(queue) - 1),
            "watching": [dict(w, price=quotes[w["symbol"]].price if quotes.get(w["symbol"]) else None) for w in self.watchlist],
            "holdings": [self._holding_view(h, quotes.get(h.symbol)) for h in holdings],
            "upcoming": upcoming,
            "upcoming_note": text.UPCOMING_NOTE,
            "blocked": blocked,
            "guard": self._guard_view(account, now),
            "sample": self.sample,
        }

    def _mismatch(self, holdings: list[Holding]) -> list[str]:
        broker = self.broker.holdings()
        if broker is None:
            return []
        app: dict[str, int] = {}
        for h in holdings:
            app[h.symbol] = app.get(h.symbol, 0) + h.quantity
        diffs = sorted(
            f"{s}: the app has {app.get(s, 0)}, Angel One has {broker.get(s, 0)}."
            for s in set(app) | set(broker) if app.get(s, 0) != broker.get(s, 0)
        )
        if diffs and self.journal.ack("holdings_ok") == json.dumps(diffs):
            return []
        return diffs

    def _sells(self, holdings: list[Holding], quotes, now: datetime) -> list[dict]:
        out = []
        for h in holdings:
            q = quotes.get(h.symbol)
            held = int(np.busday_count(h.bought_at.date(), now.date()))
            if q is not None and q.price <= h.stop:
                reason, why = "stop", text.sell_why("stop", stop=rupees(h.stop))
            elif q is not None and q.price >= h.target:
                reason, why = "target", text.sell_why("target", target=rupees(h.target))
            elif held >= self.settings.exit.max_holding_days:
                reason, why = "time", text.sell_why("time", days=held)
            else:
                continue
            out.append(dict(
                kind="sell", id=str(h.trade_id), reason=reason, **text.sell(h.symbol, h.quantity), why=why,
                button={"label": "I sold it", "action": "sold"},
                confirm={"symbol": h.symbol, "quantity": h.quantity, "price": q.price if q else None},
            ))
        return out

    def _buys(self, holdings: list[Holding], quotes, now: datetime, account: Account):
        buys, upcoming, blocked = [], [], []
        held = {h.symbol for h in holdings}
        placeholder = not self.sample and self.settings.risk.money_per_trade_is_placeholder
        for setup in self.setups:
            sig = setup.signal
            if not sig.ok or not (self.sample or sig.pattern in self.passed_rules) or placeholder:
                continue
            self.journal.note_signal(setup.id, sig.symbol, sig.pattern, sig.signal_date.date(), sig.trigger,
                                     sig.max_buy, sig.stop, sig.quantity, now)
            if self.journal.status(setup.id) in (SKIPPED, BOUGHT, CANCELLED, EXPIRED) or sig.symbol in held:
                continue
            q = quotes.get(sig.symbol)
            if q is None:
                continue
            decision = entry_for_price(sig, setup.day_number, q.price, self.settings)
            if decision.status == EntryStatus.EXPIRED:
                self.journal.set_status(setup.id, EXPIRED, now, decision.reason)
                continue
            if decision.status == EntryStatus.CANCELLED:
                self.journal.set_status(setup.id, CANCELLED, now, decision.reason)
                continue
            if decision.status != EntryStatus.BUY:
                upcoming.append({"symbol": sig.symbol, "pattern": text.PATTERN_NAMES[sig.pattern], "trigger": sig.trigger,
                                 "max_buy": sig.max_buy, "note": decision.reason})
                continue
            limit = self._limits(sig.planned_loss, holdings, now)
            block = limit.reason if not limit.allowed else account_block(account, self.settings,
                                                                           sig.quantity * sig.max_buy)
            if block:
                blocked.append({"symbol": sig.symbol, "reason": block})
                continue
            target = target_price(sig.max_buy, sig.stop, self.settings.exit.target_risk_multiple, sig.tick_size)
            buys.append(dict(
                kind="buy", id=setup.id, **text.buy(sig, sig.quantity, target), why=text.buy_why(sig),
                button={"label": "I bought it", "action": "bought"}, skip={"label": "Skip", "action": "skip"},
                confirm={"symbol": sig.symbol, "price": sig.max_buy, "trigger": sig.trigger, "quantity": sig.quantity,
                         "stop": sig.stop,
                         "planned_loss": sig.planned_loss, "limit": limit.reason},
            ))
        return buys, upcoming, blocked

    def _limits(self, new_risk: float, holdings: list[Holding], now: datetime):
        return check_new_trade(
            new_risk,
            self.journal.losses_on(now.date()),
            [h.open_risk for h in holdings],
            max(0.0, -self.journal.net_since_review()),
            self.settings.risk,
        )

    @staticmethod
    def _holding_view(h: Holding, quote) -> dict:
        return {"trade_id": h.trade_id, "symbol": h.symbol, "quantity": h.quantity, "buy_price": h.buy_price,
                "stop": h.stop, "target": h.target, "price": quote.price if quote else None}

    # --- your plan and the guardrails ------------------------------------------

    def _plan(self):
        return self.plan_store.current() if self.plan_store else None

    def _account(self, holdings: list[Holding], now: datetime) -> Account:
        return Account(
            plan=self._plan(),
            losses_today=self.journal.losses_on(now.date()),
            open_risks=tuple(h.open_risk for h in holdings),
            losses_since_review=max(0.0, -self.journal.net_since_review()),
            loss_streak=self.journal.loss_streak(),
            money_in_trades=round(sum(h.quantity * h.buy_price for h in holdings), 2),
        )

    def _sip(self, now: datetime) -> list[dict]:
        plan = self._plan()
        if not sip_due(plan, self.plan_store.months() if self.plan_store else set(), now.date()):
            return []
        amount = rupees(plan.sip_amount)
        return [dict(
            kind="invest", id="sip|" + month_key(now.date()), **text.sip(amount), why=text.sip_why(amount, plan.sip_day),
            button={"label": "I invested it", "action": "invested"},
            confirm={"amount": plan.sip_amount, "month": month_key(now.date()), "month_label": now.strftime("%B %Y")},
        )]

    def _pause(self, account: Account, now: datetime) -> dict | None:
        """Why new trades are paused until you review your losses, or None."""
        guard = self.settings.guard
        if account.loss_streak >= guard.loss_streak_pause:
            reason = streak_detail(account.loss_streak, guard.loss_streak_pause)
        elif is_paused(account.losses_since_review, self.settings.risk):
            reason = (f"Losses since your last review reached {rupees(account.losses_since_review)}, the "
                      f"{rupees(self.settings.risk.total_loss_stop)} stop.")
        else:
            return None
        last = self.journal.last_sale_day() or now.date()
        review_from = np.busday_offset(np.datetime64(last), guard.review_wait_days, roll="forward").astype(date)
        return {"reason": reason, "review_from": review_from.isoformat(), "can_review": now.date() >= review_from,
                "min_note": guard.min_review_note_chars}

    def _guard_view(self, account: Account, now: datetime) -> dict:
        risk, plan = self.settings.risk, account.plan
        emergency_ok, emergency_detail = emergency_check(plan, self.settings.invest)
        return {
            "plan": plan is not None,
            "emergency": {"ok": emergency_ok, "detail": emergency_detail},
            "risk_per_trade": risk.risk_per_trade,
            "daily": {"used": round(account.losses_today + sum(account.open_risks), 2), "limit": risk.daily_loss_limit},
            "total": {"used": round(account.losses_since_review, 2), "limit": risk.total_loss_stop},
            "streak": {"count": account.loss_streak, "pause_at": self.settings.guard.loss_streak_pause},
            "cap": {"in_trades": account.money_in_trades,
                    "cap": trading_cap(plan, self.settings.invest) if plan else None},
            "pause": self._pause(account, now),
            "learn_pause": lessons.link("losing-streaks"),
        }

    def plan_view(self) -> dict:
        """Everything the Plan screen shows."""
        now = self.clock()
        plan, s = self._plan(), self.settings.invest
        sips = self.plan_store.sips() if self.plan_store else []
        months = {x["month"] for x in sips}
        out = {
            "mode": "SAMPLE DATA" if self.sample else "LIVE",
            "sample": self.sample,
            "plan": None,
            "rules": {"emergency_months": s.emergency_months, "trading_cap_pct": s.trading_cap_pct,
                      "index_fund_expense_pct": self.settings.benchmark.index_fund_expense_pct},
            "fund_points": [point.format(fee=f"{self.settings.benchmark.index_fund_expense_pct:g}")
                            for point in text.FUND_POINTS],
            "privacy": text.PLAN_PRIVACY,
            "sips": sips[:12],
        }
        if plan is None:
            return out
        emergency_ok, emergency_detail = emergency_check(plan, s)
        holdings = self.journal.holdings()
        in_trades = round(sum(h.quantity * h.buy_price for h in holdings), 2)
        out["plan"] = {**{k: getattr(plan, k) for k in ("monthly_expenses", "emergency_fund", "sip_amount", "sip_day",
                                                        "index_fund_value", "trading_money")},
                       "saved_at": plan.saved_at.isoformat() if plan.saved_at else None}
        out["emergency"] = {"ok": emergency_ok, "detail": emergency_detail, "have": plan.emergency_fund,
                            "target": emergency_target(plan, s)}
        out["sip"] = {"due": sip_due(plan, months, now.date()), "next": next_sip_date(plan, months, now.date()).isoformat(),
                      "streak": sip_streak(months, now.date()), "recorded_total": round(sum(x["amount"] for x in sips), 2),
                      "this_month": month_key(now.date()) in months, "month": month_key(now.date()),
                      "month_label": now.strftime("%B %Y")}
        out["trading"] = {"invested": invested_total(plan), "cap": trading_cap(plan, s), "in_trades": in_trades}
        return out

    def save_plan(self, values: dict) -> dict:
        if self.plan_store is None:
            raise ActionError("There is no place to keep a plan in this session.")
        try:
            plan = plan_from_form(values)
        except PlanError as error:
            raise ActionError(str(error)) from None
        self.plan_store.save(plan, self.clock())
        return {"ok": True, "message": "Saved. Your figures stay on this computer.", "view": self.plan_view()}

    def invested(self, month: str, amount: float) -> dict:
        now = self.clock()
        plan = self._plan()
        if plan is None:
            raise ActionError("Fill in your plan first.")
        if month != month_key(now.date()):
            raise ActionError("Only this month's SIP can be recorded.")
        if not math.isfinite(amount) or amount <= 0:
            raise ActionError("Enter the amount you invested, above ₹0.")
        if not self.plan_store.record_sip(month, round(amount, 2), now):
            raise ActionError("This month's SIP is already recorded.")
        streak = sip_streak(self.plan_store.months(), now.date())
        return {"ok": True, "message": f"Recorded: {rupees(amount)} invested for {now.strftime('%B %Y')}. "
                                       f"{streak} {'month' if streak == 1 else 'months'} in a row."}

    def check_view(self) -> dict:
        """The Check a trade screen before you fill it in: your limits, the sources and recent checks."""
        now = self.clock()
        account = self._account(self.journal.holdings(), now)
        return {"mode": "SAMPLE DATA" if self.sample else "LIVE", "sample": self.sample,
                "sources": SOURCES, "symbols": sorted(w["symbol"] for w in self.watchlist),
                "guard": self._guard_view(account, now), "recent": self.journal.checks()}

    def check_trade(self, values: dict) -> dict:
        now = self.clock()
        try:
            idea = idea_from_form(values)
        except IdeaError as error:
            raise ActionError(str(error)) from None
        holdings = self.journal.holdings()
        quotes = {s.signal.symbol: self.prices.latest(s.signal.symbol) for s in self.setups}
        buys, _, _ = self._buys(holdings, quotes, now, self._account(holdings, now))
        app_buys = {b["confirm"]["symbol"] for b in buys}
        verdict = check_idea(idea, self._account(holdings, now), self.settings,
                             {w["symbol"] for w in self.watchlist}, app_buys)
        failed = [c.name for c in verdict.checks if c.result == "fail"]
        self.journal.record_check(idea.symbol, idea.source, idea.buy_price, idea.stop, idea.quantity, verdict.title,
                                  failed, now)
        return {"idea": vars(idea), "title": verdict.title, "summary": verdict.summary, "allowed": verdict.allowed,
                "checks": [{**vars(c), "learn": lessons.link(lessons.FOR_CHECK.get(c.name))} for c in verdict.checks],
                "money": verdict.money,
                "loss_at_stop": verdict.loss_at_stop, "charges": verdict.charges,
                "max_quantity": verdict.max_quantity, "can_record": 0 < idea.stop < idea.buy_price}

    def placed(self, values: dict) -> dict:
        """Record a trade you placed from a checked idea, so Today tracks its exit and the limits count it."""
        now = self.clock()
        try:
            idea = idea_from_form(values)
        except IdeaError as error:
            raise ActionError(str(error)) from None
        if not 0 < idea.stop < idea.buy_price:
            raise ActionError("A trade needs a stop-loss below the buy price before it can be recorded.")
        tick = self.settings.data.default_tick_size
        target = target_price(idea.buy_price, idea.stop, self.settings.exit.target_risk_multiple, tick)
        trade_id = f"{idea.source}|{idea.symbol}|{now.isoformat(timespec='seconds')}"
        self.journal.record_buy(trade_id, idea.symbol, idea.quantity, idea.buy_price, idea.stop, target, now)
        return {"ok": True, "message": f"Recorded: bought {idea.quantity} {idea.symbol} at {rupees(idea.buy_price)}. "
                                       f"Place the stop-loss at {rupees(idea.stop)} now if it is not in yet. Target "
                                       f"{rupees(target)}, or sell after {self.settings.exit.max_holding_days} "
                                       "trading days. Today tracks it from now on."}

    def review_view(self, month: str | None = None) -> dict:
        """The monthly review for `month` (YYYY-MM), this month by default."""
        now = self.clock()
        month = month or month_key(now.date())
        if not review.MONTH.match(month):
            raise ActionError("Choose a month as YYYY-MM.")
        trades, signals = self.journal.trades(), self.journal.signals()
        checks, reviews = self.journal.checks(limit=None), self.journal.reviews()
        sips = self.plan_store.sips() if self.plan_store else []
        closes = self.index_closes() if self.index_closes else None
        out = review.monthly(month, now.date(), trades, signals, checks, reviews, sips, self._plan(), closes,
                             self.settings.exit.max_holding_days)
        out.update(mode="SAMPLE DATA" if self.sample else "LIVE", sample=self.sample,
                   months=review.months_with_activity(now.date(), trades, signals, checks, reviews, sips))
        return out

    def reviewed(self, note: str) -> dict:
        now = self.clock()
        pause = self._pause(self._account(self.journal.holdings(), now), now)
        if pause is None:
            raise ActionError("Nothing to review: trading is not paused.")
        note = (note or "").strip()
        if len(note) < pause["min_note"]:
            raise ActionError(f"Write at least {pause['min_note']} characters about what went wrong.")
        if not pause["can_review"]:
            raise ActionError(f"You can review from {pause['review_from']}, the next trading day after your last sale. "
                              "A night's gap helps the review be a real one.")
        self.journal.record_review(note, now)
        return {"ok": True, "message": "Review noted in your journal. The pause is lifted; the loss limits start again "
                                       "from now."}

    # --- actions -----------------------------------------------------------

    def bought(self, setup_id: str, price: float, quantity: int) -> dict:
        now = self.clock()
        setup = self._setup(setup_id)
        sig = setup.signal
        if self.journal.status(setup_id) == BOUGHT:
            raise ActionError("This buy is already recorded.")
        if not 1 <= quantity <= sig.quantity:
            raise ActionError(f"Quantity must be from 1 to {sig.quantity}, the most the risk rules allow.")
        if not sig.trigger < price <= sig.max_buy:
            raise ActionError(f"The rules allow buying only above {rupees(sig.trigger)} and up to {rupees(sig.max_buy)}.")
        planned = quantity * (price - sig.stop)
        holdings = self.journal.holdings()
        limit = self._limits(planned, holdings, now)
        if not limit.allowed:
            raise ActionError(limit.reason)
        block = account_block(self._account(holdings, now), self.settings, quantity * price)
        if block:
            raise ActionError(block)
        target = target_price(price, sig.stop, self.settings.exit.target_risk_multiple, sig.tick_size)
        self.journal.record_buy(setup_id, sig.symbol, quantity, price, sig.stop, target, now)
        return {"ok": True, "message": f"Recorded: bought {quantity} {sig.symbol} at {rupees(price)}. "
                                       f"Place the stop-loss at {rupees(sig.stop)} now. Target {rupees(target)}."}

    def skipped(self, setup_id: str) -> dict:
        self._setup(setup_id)
        self.journal.set_status(setup_id, SKIPPED, self.clock(), "You skipped it.")
        return {"ok": True, "message": "Skipped. It is kept in the journal."}

    def sold(self, trade_id: int, price: float) -> dict:
        holding = next((h for h in self.journal.holdings() if h.trade_id == trade_id), None)
        if holding is None:
            raise ActionError("No open trade with that number.")
        if price <= 0:
            raise ActionError("Enter the price you sold at.")
        charges = round_trip_charges(holding.quantity * holding.buy_price, holding.quantity * price, self.settings.costs)
        net = round(holding.quantity * (price - holding.buy_price) - charges.total, 2)
        reason = "stop" if price <= holding.stop else "target" if price >= holding.target else "other"
        self.journal.record_sell(trade_id, price, net, reason, self.clock())
        return {"ok": True, "message": f"Recorded: sold {holding.quantity} {holding.symbol} at {rupees(price)}. "
                                       f"Result after estimated charges: {rupees(net)}."}

    def holdings_ok(self) -> dict:
        diffs = self._mismatch(self.journal.holdings())
        self.journal.set_ack("holdings_ok", json.dumps(diffs))
        return {"ok": True, "message": "Noted. Advice continues with the app's holdings."}

    def _setup(self, setup_id: str) -> Setup:
        setup = next((s for s in self.setups if s.id == setup_id), None)
        if setup is None:
            raise ActionError("That signal is not on the screen any more.")
        return setup

    # --- the detailed screen ---------------------------------------------------

    def detail(self, symbol: str) -> dict:
        setup = next((s for s in self.setups if s.signal.symbol == symbol), None)
        candles = setup.candles if setup else self.candles_by_symbol.get(symbol)
        if candles is None:
            raise ActionError(f"No candles for {symbol}.")
        lv = self.settings.levels
        t = len(candles) - 1
        out = {
            "symbol": symbol,
            "mode": "SAMPLE DATA" if self.sample else "LIVE",
            "data_time": self.data_time,
            "candles": [
                {"date": str(r.date.date()), "open": r.open, "high": r.high, "low": r.low, "close": r.close}
                for r in candles.tail(90).itertuples()
            ],
            "support": [x.price for x in support_levels(candles, t, lv)],
            "resistance": [x.price for x in resistance_levels(candles, t, lv)],
            "signal": None,
            "past_record": past_record(),
            "journal": self.journal.signals(),
            "trades": self.journal.closed_trades(),
            "upcoming_note": text.UPCOMING_NOTE,
        }
        if setup:
            sig = setup.signal
            target = target_price(sig.max_buy, sig.stop, self.settings.exit.target_risk_multiple, sig.tick_size)
            out["signal"] = {
                "pattern": text.PATTERN_NAMES.get(sig.pattern, sig.pattern),
                "date": str(sig.signal_date.date()),
                "trigger": sig.trigger, "max_buy": sig.max_buy, "stop": sig.stop, "target": target,
                "quantity": sig.quantity, "planned_loss": sig.planned_loss,
                "checks": [{"name": c.name, "passed": c.passed, "detail": c.detail} for c in sig.checks],
                "disproved_if": sig.disproved_if,
                "allowed": self.sample or sig.pattern in self.passed_rules,
            }
        return out


def passed_rules(path=FINAL_RECORD) -> set[str]:
    """Rules that passed the one final test. None has until reports/final-test.json says so."""
    try:
        record = json.loads(open(path).read())
    except (OSError, ValueError):
        return set()
    return {name for name, ok in record.get("passed", {}).items() if ok}


def past_record(path=DEV_REPORT) -> dict | None:
    """A few lines of each rule's development backtest, read from its report."""
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except OSError:
        return None
    wanted = {"Bought": "trades", "Win rate": "win_rate", "Net profit after all costs": "net",
              "Worst fall from a peak": "worst_fall"}
    out: dict = {"breakout": {}, "hammer": {}, "source": "development period (2012–2022), not the final test"}
    for line in lines:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and cells[0] in wanted:
            out["breakout"][wanted[cells[0]]] = cells[1]
            out["hammer"][wanted[cells[0]]] = cells[2]
    return out if out["breakout"] else None


def sample_price(signal: Signal, where: str, holding: Holding | None = None) -> float:
    """A made-up price for the sample controls: waiting, a valid buy, too high, the stop or the target."""
    tick = signal.tick_size
    if where == "wait":
        return round_to_tick(signal.trigger * 0.995, tick, "down")
    if where == "buy":
        return round_to_tick(signal.trigger + tick, tick)
    if where == "too_high":
        return round_to_tick(signal.max_buy * 1.005, tick, "up")
    if where == "stop":
        return round_to_tick((holding.stop if holding else signal.stop) - tick, tick, "down")
    if where == "target":
        return round_to_tick(holding.target + tick if holding else signal.max_buy * 1.05, tick, "up")
    raise ValueError(where)
