"""What the screens show, worked out from the engine, the journal and the prices.

One instruction at a time, in this order:

1. Stale prices in market hours: "Wait. Don't trade." and no buys.
2. The app's holdings differ from Angel One's: ask before any advice.
3. Sells (stop, target, time limit), before
4. Buys the engine allows now, within the loss limits.
5. Otherwise "Nothing to do now".

A buy is shown only for a rule that passed its final test (reports/final-test.json),
or in the sample session, which is labelled as such. Outside the sample session no
buy is shown while money per trade is still a placeholder.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

import numpy as np
import pandas as pd

from ..backtest.costs import round_trip_charges
from ..engine import EntryStatus, entry_for_price
from ..levels import resistance_levels, support_levels
from ..patterns import Signal
from ..risk import check_new_trade, round_to_tick, rupees, target_price
from ..settings import PROJECT_ROOT, Settings
from . import text
from .journal import BOUGHT, CANCELLED, EXPIRED, SKIPPED, Holding, Journal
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

        sells = [] if stale else self._sells(holdings, quotes, now)
        buys, upcoming, blocked = ([], [], []) if stale else self._buys(holdings, quotes, now)

        if stale:
            queue = [dict(kind="wait", **text.WAIT, why=text.wait_why(seconds))]
        elif mismatch:
            queue = [dict(kind="holdings", **text.HOLDINGS, why=mismatch, button={"label": "I've checked: the app is right",
                                                                                  "action": "holdings_ok"})]
        else:
            queue = sells + buys
        instruction = queue[0] if queue else dict(kind="nothing", **text.NOTHING, why=[])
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

    def _buys(self, holdings: list[Holding], quotes, now: datetime):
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
            if not limit.allowed:
                blocked.append({"symbol": sig.symbol, "reason": limit.reason})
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
        limit = self._limits(planned, self.journal.holdings(), now)
        if not limit.allowed:
            raise ActionError(limit.reason)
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
