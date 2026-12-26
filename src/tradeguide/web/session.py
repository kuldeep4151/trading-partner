"""Build the screens' state for your data or for the sample session."""

from __future__ import annotations

from datetime import date, datetime, time
from functools import lru_cache
from pathlib import Path
from typing import Callable

from ..candles import load_csv
from ..demo import SAMPLE_DIR
import numpy as np

from ..backtest.costs import round_trip_charges
from ..engine import scan_day, scan_history
from ..invest import month_key, plan_from_form
from ..settings import Settings
from .advice import App, Setup, passed_rules, sample_price
from .journal import JOURNAL_PATH, SAMPLE_JOURNAL_PATH, Journal
from .plan_store import PLAN_PATH, PlanStore
from .prices import ManualHoldings, ManualPrices, NoBrokerHoldings, NoFeed, india_now

# A made-up plan for the sample session: the emergency fund is full and the trading money cap is ₹70,000.
SAMPLE_PLAN = {"monthly_expenses": 40000, "emergency_fund": 240000, "sip_amount": 10000, "sip_day": 1,
               "index_fund_value": 600000, "trading_money": 100000}


@lru_cache(maxsize=16)
def _sample_scan(path: str, settings: Settings):
    """The sample file's candles and its signals that passed every rule. Pure, so it is computed once."""
    candles = load_csv(path)
    return candles, [s for s in scan_history(candles, settings, Path(path).stem) if s.ok]


class SampleSession:
    """Made-up candles, with prices and holdings moved by the sample controls."""

    def __init__(self, settings: Settings, journal_path: Path | str = SAMPLE_JOURNAL_PATH,
                 clock: Callable[[], datetime] = india_now, sample_dir: Path = SAMPLE_DIR):
        self.settings = settings
        self.journal_path = Path(journal_path)
        self.plan_path = self.journal_path.with_name("plan-sample.sqlite")  # data/plan-sample.sqlite by default
        self.clock = clock
        self.prices = ManualPrices(clock)
        self.broker = ManualHoldings(None)
        setups, watch, charts, last_day = [], [], {}, None
        for path in sorted(Path(sample_dir).glob("*.csv")):
            candles, signals = _sample_scan(str(path), settings)
            symbol = path.stem
            if signals:
                sig = signals[-1]
                t = int(candles.index[candles["date"] == sig.signal_date][0])
                shown = candles.iloc[: t + 1].reset_index(drop=True)
                setups.append(Setup(sig, shown, day_number=1))
                self.prices.set(symbol, sample_price(sig, "wait"))
            else:
                shown = candles
            charts[symbol] = shown
            day = shown["date"].iloc[-1].date()
            last_day = max(last_day, day) if last_day else day
            watch.append({"symbol": symbol, "last_close": float(shown["close"].iloc[-1]), "date": str(day)})
            if symbol not in self.prices.quotes:
                self.prices.set(symbol, float(shown["close"].iloc[-1]))
        self.app = App(
            settings=settings,
            sample=True,
            setups=setups,
            watchlist=watch,
            data_time=f"Sample candles up to {last_day}; prices come from the sample controls.",
            journal=Journal(self.journal_path),
            prices=self.prices,
            broker=self.broker,
            clock=clock,
            always_open=True,
            candles_by_symbol=charts,
            plan_store=self._sample_plan(),
        )

    def _sample_plan(self) -> PlanStore:
        """The made-up plan, with this month's SIP already recorded so the screens start calm."""
        store = PlanStore(self.plan_path)
        if store.current() is None:
            now = self.clock()
            store.save(plan_from_form(SAMPLE_PLAN), now)
            store.record_sip(month_key(now.date()), SAMPLE_PLAN["sip_amount"], now)
        return store

    def _plan_control(self, action: str) -> dict:
        store, now = self.app.plan_store, self.clock()
        if action == "sip_due":
            store.forget_sip(month_key(now.date()))
            return {"ok": True, "message": "This month's sample SIP is due again."}
        if action in ("emergency_short", "emergency_full"):
            fund = 100000 if action == "emergency_short" else SAMPLE_PLAN["emergency_fund"]
            store.save(plan_from_form({**SAMPLE_PLAN, "emergency_fund": fund}), now)
            return {"ok": True, "message": f"Sample emergency fund set to ₹{fund:,}."}
        # Two of your own ideas stopped out, the last sold two trading days ago, so the pause and the review can be
        # tried today. Their results use the real charges, so the monthly review adds up.
        last = np.busday_offset(np.datetime64(now.date()), -2, roll="backward")
        symbol = self.app.watchlist[0]["symbol"]
        for n, quantity in enumerate((50, 60)):
            bought = datetime.combine(np.busday_offset(last, n - 4).astype(date), time(10, 0), tzinfo=now.tzinfo)
            sold = datetime.combine(np.busday_offset(last, n - 1).astype(date), time(15, 0), tzinfo=now.tzinfo)
            charges = round_trip_charges(quantity * 100.0, quantity * 93.0, self.settings.costs).total
            trade = self.app.journal.record_buy(f"own|{symbol}|{bought.isoformat()}", symbol, quantity, 100.0, 93.0,
                                                114.0, bought)
            self.app.journal.record_sell(trade, 93.0, round(quantity * -7.0 - charges, 2), "stop", sold)
        return {"ok": True, "message": "Two losing sample trades added: the losing-streak pause is on."}

    def control(self, action: str, symbol: str | None = None) -> dict:
        """The sample controls: move a price, stop or resume the feed, fake a holdings mismatch, start over."""
        app = self.app
        if action == "stale":
            self.prices.stop()
            return {"ok": True, "message": "Sample price feed stopped. After 60 seconds the screens say wait."}
        if action == "resume":
            self.prices.resume()
            return {"ok": True, "message": "Sample price feed running again."}
        holdings = app.journal.holdings()
        if action in ("mismatch", "match"):
            current = {}
            for h in holdings:
                current[h.symbol] = current.get(h.symbol, 0) + h.quantity
            if action == "mismatch":
                first = (holdings[0].symbol if holdings else app.watchlist[0]["symbol"])
                current[first] = current.get(first, 0) + 5
            self.broker.value = current
            app.journal.set_ack("holdings_ok", "")
            return {"ok": True, "message": "Angel One holdings faked " + ("to differ." if action == "mismatch" else "to match.")}
        if action == "reset":
            self.journal_path.unlink(missing_ok=True)
            self.plan_path.unlink(missing_ok=True)
            self.__init__(self.settings, self.journal_path, self.clock)
            return {"ok": True, "message": "Sample session started again."}
        if action in ("sip_due", "emergency_short", "emergency_full", "losses"):
            return self._plan_control(action)
        if symbol is None:  # default: the held share for stop/target, else the first signal
            symbol = holdings[0].symbol if holdings and action in ("stop", "target") else (
                app.setups[0].signal.symbol if app.setups else None)
        setup = next((x for x in app.setups if x.signal.symbol == symbol), None)
        holding = next((h for h in holdings if h.symbol == symbol), None)
        if setup is None or action not in ("wait", "buy", "too_high", "stop", "target"):
            return {"ok": False, "message": "Nothing to move for that control."}
        price = sample_price(setup.signal, action, holding)
        self.prices.set(setup.signal.symbol, price)
        return {"ok": True, "message": f"Sample price of {setup.signal.symbol} set to ₹{price:,.2f}."}


def live_app(settings: Settings, clock: Callable[[], datetime] = india_now, journal_path=JOURNAL_PATH,
             plan_path=PLAN_PATH) -> App:
    """Your stored Angel One daily candles. There is no live price feed until stage 4."""
    from ..data.adjust import load_actions
    from ..data.history import load_history
    from ..data.store import DB_PATH, Store
    from ..data.watchlist import WatchlistError, load_watchlist

    setups, watch, charts, last_day = [], [], {}, None
    if DB_PATH.exists():
        try:
            symbols = [w.symbol for w in load_watchlist()]
        except WatchlistError:
            symbols = []
        series, _ = load_history(Store(), symbols, load_actions())
        valid = settings.entry.valid_days
        for symbol, s in sorted(series.items()):
            candles = s.candles
            last = len(candles) - 1
            for t in range(max(settings.levels.lookback_days, last - valid + 1), last + 1):
                for sig in scan_day(candles, settings, symbol, t, s.tick_size):
                    if sig.ok:
                        setups.append(Setup(sig, candles.iloc[: t + 1].reset_index(drop=True), day_number=last - t + 1))
            charts[symbol] = candles
            day = candles["date"].iloc[-1].date()
            last_day = max(last_day, day) if last_day else day
            watch.append({"symbol": symbol, "last_close": float(candles["close"].iloc[-1]), "date": str(day)})
    data_time = (f"Daily candles up to {last_day} (Angel One). No live prices yet: they arrive in stage 4."
                 if last_day else "No Angel One data stored. Run: python -m tradeguide.data fetch")
    return App(
        settings=settings,
        sample=False,
        setups=setups,
        watchlist=watch,
        data_time=data_time,
        journal=Journal(journal_path),
        prices=NoFeed(),
        broker=NoBrokerHoldings(),
        clock=clock,
        passed_rules=passed_rules(),
        candles_by_symbol=charts,
        plan_store=PlanStore(plan_path),
        index_closes=_index_closes,
    )


def _index_closes():
    """The stored Nifty 50 closes by day, or None when none are stored."""
    from ..data.history import load_index
    from ..data.store import DB_PATH, Store

    if not DB_PATH.exists():
        return None
    index = load_index(Store())
    return None if index is None else index.set_index("date")["close"]

