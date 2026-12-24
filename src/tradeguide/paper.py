"""Forward paper test of momentum D, with F and an index fund beside it (docs/paper-test.md).

    python -m tradeguide.paper start             record the plan, once
    python -m tradeguide.paper update            fetch new daily candles, then report
    python -m tradeguide.paper update --no-fetch report from what is already stored

No real money and no instructions. It runs the backtest's own simulator, so the
paper results follow exactly the tested rules. Two things keep it honest:

- daily candles are frozen in data/paper/ as first seen, so a later
  re-adjustment by Angel One cannot rewrite what the test saw;
- the members used at each monthly decision are recorded when the decision is
  first seen, from config/nifty50.csv as it stands then.

The plan stores a fingerprint of the [momentum], [costs], [tax] and [benchmark]
settings; if they change, the test stops, because a changed rule is no longer
the rule that was registered.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable

import pandas as pd

from .backtest.__main__ import _write
from .backtest.momentum import (
    build_panel,
    fund_curve,
    pass_rule,
    simulate,
    statistics,
    worst_fall,
)
from .candles import COLUMNS, CandleError, validate
from .data.adjust import adjust_candles, load_actions
from .data.history import Series, last_completed_day, repair_slips
from .data.instruments import NIFTY_50_INDEX
from .data.store import DATA_DIR, Store
from .data.watchlist import load_watchlist
from .momentum import ABSOLUTE, MANAGED, VARIANTS
from .risk import rupees
from .settings import PROJECT_ROOT, Settings, load_settings

PAPER_DIR = DATA_DIR / "paper"
SUMMARY_PATH = PROJECT_ROOT / "reports" / "paper-summary.json"
FIRST_MONTH = date(2026, 12, 1)  # the first decision is December 2026's last trading day (docs/paper-test.md)
HISTORY_DAYS = 550  # calendar days of candles before the first decision, for the 12-month lookback
NOT_TRADES = ("trimmed to its target", "end of the test")


class PaperError(RuntimeError):
    pass


def fingerprint(settings: Settings) -> str:
    """Short hash of the settings the registered rules depend on."""
    parts = (settings.momentum, settings.costs, settings.tax, settings.benchmark)
    return hashlib.sha256(repr(parts).encode()).hexdigest()[:12]


class PaperBook:
    """The paper test's own files: the plan, frozen candles and recorded member lists."""

    def __init__(self, folder: Path | str = PAPER_DIR):
        self.folder = Path(folder)
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.folder, 0o700)
        self.db = self.folder / "paper.sqlite"
        self.db.touch(mode=0o600, exist_ok=True)
        os.chmod(self.db, 0o600)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS candles (
                    symbol TEXT NOT NULL, date TEXT NOT NULL, open REAL NOT NULL, high REAL NOT NULL,
                    low REAL NOT NULL, close REAL NOT NULL, volume REAL NOT NULL, first_seen TEXT NOT NULL,
                    PRIMARY KEY (symbol, date));
                CREATE TABLE IF NOT EXISTS members (
                    decision_date TEXT PRIMARY KEY, symbols TEXT NOT NULL, recorded_on TEXT NOT NULL);
            """)

    @property
    def plan_path(self) -> Path:
        return self.folder / "plan.json"

    def plan(self) -> dict | None:
        return json.loads(self.plan_path.read_text()) if self.plan_path.exists() else None

    def save_plan(self, plan: dict) -> None:
        self.plan_path.write_text(json.dumps(plan, indent=2) + "\n")
        os.chmod(self.plan_path, 0o600)

    def freeze(self, symbol: str, candles: pd.DataFrame, today: date) -> int:
        """Keep candles not seen before. Ones already frozen are never changed."""
        rows = [(symbol, d.date().isoformat(), o, h, l, c, v, today.isoformat())
                for d, o, h, l, c, v in zip(candles["date"], candles["open"], candles["high"], candles["low"],
                                            candles["close"], candles["volume"])]
        with closing(sqlite3.connect(self.db)) as db, db:
            before = db.total_changes
            db.executemany("INSERT OR IGNORE INTO candles VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
            return db.total_changes - before

    def frozen(self, symbol: str) -> pd.DataFrame:
        with closing(sqlite3.connect(self.db)) as db:
            rows = db.execute("SELECT date, open, high, low, close, volume FROM candles WHERE symbol = ? ORDER BY date",
                              (symbol,)).fetchall()
        frame = pd.DataFrame(rows, columns=COLUMNS)
        frame["date"] = pd.to_datetime(frame["date"])
        return frame

    def record_members(self, decision: date, symbols: Iterable[str], today: date) -> None:
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT OR IGNORE INTO members VALUES (?, ?, ?)",
                       (decision.isoformat(), json.dumps(sorted(symbols)), today.isoformat()))

    def members(self) -> dict[date, frozenset[str]]:
        with closing(sqlite3.connect(self.db)) as db:
            rows = db.execute("SELECT decision_date, symbols FROM members").fetchall()
        return {date.fromisoformat(d): frozenset(json.loads(s)) for d, s in rows}


def start(book: PaperBook, settings: Settings, today: date) -> dict:
    """Record the plan. Refuses if a plan exists: there is only one paper test."""
    if book.plan() is not None:
        raise PaperError(f"The paper test already started on {book.plan()['created']}. It cannot be restarted.")
    if today >= FIRST_MONTH + timedelta(days=31):
        raise PaperError("The registered first decision (December 2026) has passed; register a new start first.")
    plan = {
        "created": today.isoformat(),
        "first_month": FIRST_MONTH.isoformat(),
        "main": MANAGED,
        "comparison": ABSOLUTE,
        "capital": settings.momentum.capital,
        "fingerprint": fingerprint(settings),
        "registered_in": "docs/paper-test.md",
    }
    book.save_plan(plan)
    return plan


def needed_symbols(book: PaperBook, watchlist: set[str]) -> set[str]:
    recorded = set().union(*book.members().values()) if book.members() else set()
    return watchlist | recorded


def update(book: PaperBook, settings: Settings, store: Store, watchlist: set[str], today: date,
           fetch: Callable[[set[str]], None] | None = None) -> dict:
    """Freeze new candles, record any new monthly decision's members, simulate and summarise."""
    plan = book.plan()
    if plan is None:
        raise PaperError("No paper test yet. Run: python -m tradeguide.paper start")
    if plan["fingerprint"] != fingerprint(settings):
        raise PaperError("The momentum, cost, tax or benchmark settings changed since the paper test was registered. "
                         "A changed rule is no longer the registered one, so the test stops here.")
    symbols = needed_symbols(book, watchlist)
    if fetch is not None:
        fetch(symbols)
    since = pd.Timestamp(FIRST_MONTH - timedelta(days=HISTORY_DAYS))
    for symbol in sorted(symbols | {NIFTY_50_INDEX.symbol}):
        raw = store.candles(symbol)
        book.freeze(symbol, raw[raw["date"] >= since], today)

    index = book.frozen(NIFTY_50_INDEX.symbol)
    days = list(index["date"])
    for k in range(len(days) - 1):
        if days[k].month != days[k + 1].month and days[k].date() >= FIRST_MONTH:
            book.record_members(days[k].date(), watchlist, today)
    recorded = book.members()
    if not recorded:
        return {"status": "waiting", "headline": "Waiting for the first monthly decision.",
                "detail": "The first decision is December 2026's last trading day; paper trades follow at the next "
                          "open. Run the update again after that.",
                "data_through": str(days[-1].date()) if days else None}

    series = _frozen_series(book, store, symbols)
    opens, closes = build_panel(series, index, None)
    ticks = {s: v.tick_size for s, v in series.items()}
    members_on = lambda d: recorded.get(d, frozenset(watchlist))
    index_close = index["close"].to_numpy(dtype=float)
    runs = {v: simulate(v, "paper", opens, closes, index_close, members_on, ticks, settings, FIRST_MONTH, pause=True)
            for v in (MANAGED, ABSOLUTE)}
    first_day = runs[MANAGED].equity.index[0].date()
    fund_equity = fund_curve(index, first_day, settings)
    return _summary(runs, fund_equity, settings, first_day, recorded)


def _frozen_series(book: PaperBook, store: Store, symbols: set[str]) -> dict[str, Series]:
    instruments, actions, out = store.instruments(), load_actions(), {}
    for symbol in sorted(symbols):
        raw = book.frozen(symbol)
        if raw.empty:
            continue
        raw, repaired = repair_slips(raw)
        adjusted, applied, _ = adjust_candles(symbol, raw, actions)
        try:
            candles = validate(adjusted)
        except CandleError:
            continue
        tick = instruments[symbol].tick_size if symbol in instruments else 0.05
        out[symbol] = Series(symbol, candles, tick, tuple(applied), repaired)
    return out


def _summary(runs, fund_equity: pd.Series, settings: Settings, first_day: date, recorded) -> dict:
    m = settings.momentum
    main = runs[MANAGED]
    fund_value = float(fund_equity.iloc[-1])
    out = {
        "status": "running",
        "headline": "Paper test running: no real money, no instructions.",
        "started": str(first_day),
        "data_through": str(main.equity.index[-1].date()),
        "decisions": len(recorded),
        "months_needed": m.min_monthly_returns,
        "index_value": round(fund_value),
        "index_worst_fall_pct": round(worst_fall(fund_equity)[1], 1),
        "strategies": {},
    }
    for variant, run in runs.items():
        stats = statistics(run, fund_equity)
        holdings = sorted((s.symbol, s.quantity, str(s.bought)) for s in run.sales if s.reason == "end of the test")
        out["strategies"][variant] = {
            "name": VARIANTS[variant],
            "value": round(run.final_value),  # if everything were sold at the last close, before tax
            "worst_fall_pct": round(worst_fall(run.equity)[1], 1),
            "months": stats["months"],
            "completed_trades": sum(1 for s in run.sales if s.reason not in NOT_TRADES),
            "average_in_shares_pct": round(float((run.invested / run.equity).mean() * 100)),
            "pauses": [str(d) for d in run.pauses],
            "holdings": [{"symbol": s, "quantity": q, "bought": b} for s, q, b in holdings],
            "judgeable": stats["months"] >= m.min_monthly_returns,
            "pass_rule": [{"name": n, "passed": ok, "detail": d} for n, ok, d in pass_rule(run, fund_equity, settings)],
        }
    return out


def render(summary: dict) -> str:
    lines = ["# Paper test: momentum D, forward from 2026-12-31", "",
             "No real money and no instructions. Registered in docs/paper-test.md before any code was written.", ""]
    if summary["status"] == "waiting":
        return "\n".join(lines + [summary["headline"], "", summary["detail"]])
    lines += [f"First paper trades {summary['started']}; data up to {summary['data_through']}; "
              f"{summary['decisions']} monthly decisions so far. It is judged once there are "
              f"{summary['months_needed']} monthly returns.", "",
              "| Strategy | Value if sold at the last close | Worst fall | Monthly returns | Completed trades | Average in shares |",
              "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for s in summary["strategies"].values():
        lines.append(f"| {s['name']} | {rupees(s['value'])} | {s['worst_fall_pct']}% | {s['months']} | "
                     f"{s['completed_trades']} | {s['average_in_shares_pct']}% |")
    lines += [f"| Nifty 50 index fund | {rupees(summary['index_value'])} | {summary['index_worst_fall_pct']}% | | | 100% |", ""]
    main = summary["strategies"][MANAGED]
    lines += ["Paper holdings of D at the last close: "
              + (", ".join(f"{h['symbol']} {h['quantity']}" for h in main["holdings"]) or "none") + "."]
    return "\n".join(lines)


def _fetch(symbols: set[str]) -> None:
    """Log in and fetch daily candles for the paper test's shares, one fetch at a time."""
    from .data.history import fetch_history
    from .data.instruments import download_master, find_equities
    from .data.secrets import load_secrets
    from .data.smartapi import SmartApi
    from .data.store import fetch_lock

    settings = load_settings()
    store = Store()
    known = store.instruments()
    missing = sorted(symbols - set(known))
    if missing:
        found, _ = find_equities(download_master(), missing, series=("EQ", "BE"))
        store.save_instruments(found)
        known = store.instruments()
    instruments = [known[s] for s in sorted(symbols) if s in known] + [NIFTY_50_INDEX]
    with fetch_lock(), SmartApi(load_secrets()) as api:
        fetch_history(api, store, instruments, settings.data.history_start,
                      last_completed_day(datetime.now().astimezone()), progress=lambda line: None)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tradeguide.paper", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("start", help="record the paper test's plan, once")
    up = commands.add_parser("update", help="fetch new candles, record decisions, report")
    up.add_argument("--no-fetch", action="store_true", help="use only what is already stored")
    args = parser.parse_args(argv)
    settings = load_settings()
    book = PaperBook()
    today = datetime.now().astimezone().date()
    try:
        if args.command == "start":
            plan = start(book, settings, today)
            print(f"Paper test registered on {plan['created']}: first decision in December 2026. "
                  "Run `python -m tradeguide.paper update` after each month-end.")
            return 0
        watchlist = {w.symbol for w in load_watchlist()}
        summary = update(book, settings, Store(), watchlist, today, fetch=None if args.no_fetch else _fetch)
    except PaperError as error:
        print(error)
        return 1
    SUMMARY_PATH.parent.mkdir(mode=0o700, exist_ok=True)
    SUMMARY_PATH.write_text(json.dumps(summary, indent=2) + "\n")
    return _write(render(summary), "paper.md")


if __name__ == "__main__":
    sys.exit(main())
