"""Manage the local Angel One price history.

    python -m tradeguide.data fetch     download missing daily candles for the watchlist
    python -m tradeguide.data fetch --former-members
                                        daily candles for past Nifty 50 members, development period only
    python -m tradeguide.data fetch-intraday
                                        download 15-minute candles, development period only
    python -m tradeguide.data status    show what is stored
    python -m tradeguide.data delete    delete all stored Angel One data
    python -m tradeguide.data delete --plan
                                        delete your plan's figures and SIP records instead

fetch reads your login from config/secrets.toml. It never prints it.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta

from ..settings import load_settings
from .history import fetch_history, fetch_intraday, last_completed_day
from .instruments import NIFTY_50_INDEX, download_master, find_equities
from .secrets import SecretsError, load_secrets
from .smartapi import SmartApi, SmartApiError
from .store import DB_PATH, FetchRunning, Store, delete_local_data, fetch_lock
from .watchlist import WatchlistError, load_watchlist


def fetch(intraday: bool = False, former: bool = False, for_final: bool = False) -> int:
    try:
        with fetch_lock():
            if intraday:
                return _fetch_intraday()
            return _fetch_former(for_final) if former else _fetch()
    except FetchRunning as error:
        print(error)
        return 1


def _fetch_intraday() -> int:
    """15-minute candles from the intraday start to the day before the holdout, never into it."""
    settings = load_settings()
    try:
        watchlist = load_watchlist()
        secrets = load_secrets()
    except (WatchlistError, SecretsError) as error:
        print(error)
        return 1
    store = Store()
    known = store.instruments()
    instruments = [known[w.symbol] for w in watchlist if w.symbol in known]
    if len(instruments) < len(watchlist):
        print("Some shares have no instrument record yet. Run: python -m tradeguide.data fetch")
        return 1
    start = settings.situation.intraday_start
    end = min(settings.backtest.holdout_start - timedelta(days=1), last_completed_day(datetime.now().astimezone()))
    print(f"Fetching 15-minute candles from {start} to {end} (development period only).")
    try:
        with SmartApi(secrets) as api:
            problems = fetch_intraday(api, store, instruments, start, end)
    except SmartApiError as error:
        print(f"Login failed: {error}")
        return 1
    for p in problems:
        print(f"Problem: {p.symbol}: {p.reason}")
    return 1 if problems else 0


def _fetch() -> int:
    settings = load_settings()
    try:
        watchlist = load_watchlist()
        secrets = load_secrets()
    except (WatchlistError, SecretsError) as error:
        print(error)
        return 1
    print(f"Watchlist: {len(watchlist)} shares. Downloading Angel One's instrument list...")
    found, missing = find_equities(download_master(), [w.symbol for w in watchlist])
    if missing:
        print(f"Not in Angel One's instrument list, so left out: {', '.join(missing)}")
    store = Store()
    store.save_instruments([*found, NIFTY_50_INDEX])
    end = last_completed_day(datetime.now().astimezone())
    print(f"Fetching daily candles from {settings.data.history_start} to {end}. This respects Angel One's rate limits.")
    try:
        with SmartApi(secrets) as api:
            problems = fetch_history(api, store, [*found, NIFTY_50_INDEX], settings.data.history_start, end)
    except SmartApiError as error:
        print(f"Login failed: {error}")
        return 1
    print(f"\nStored in {DB_PATH} (only you can read it).")
    for p in problems:
        print(f"Problem: {p.symbol}: {p.reason}")
    return 1 if problems else 0


def _fetch_former(for_final: bool = False) -> int:
    """Daily candles for shares that were Nifty 50 members but are not now.

    Normally stops the day before the holdout starts, so the untouched period is not
    downloaded for them. `for_final` extends it to the last completed day and to
    members of the untouched period too: run it only when the final test is about to run.
    """
    from ..membership import MembershipError, load_membership

    settings = load_settings()
    try:
        today = {w.symbol for w in load_watchlist()}
        secrets = load_secrets()
        membership = load_membership(today)
    except (WatchlistError, SecretsError, MembershipError) as error:
        print(error)
        return 1
    end = settings.backtest.holdout_start - timedelta(days=1)
    if for_final:
        end = last_completed_day(datetime.now().astimezone())
    former = sorted(membership.ever(settings.data.history_start, end) - today)
    print(f"{len(former)} former members. Downloading Angel One's instrument list...")
    found, missing = find_equities(download_master(), former, series=("EQ", "BE"))
    if missing:
        print(f"No Angel One instrument, so no data: {', '.join(missing)}")
    store = Store()
    store.save_instruments(found)
    period = "including the untouched period, for the final test" if for_final else "development period only"
    print(f"Fetching daily candles from {settings.data.history_start} to {end} ({period}).")
    try:
        with SmartApi(secrets) as api:
            problems = fetch_history(api, store, found, settings.data.history_start, end)
    except SmartApiError as error:
        print(f"Login failed: {error}")
        return 1
    for p in problems:
        print(f"Problem: {p.symbol}: {p.reason}")
    return 1 if problems else 0


def status() -> int:
    if not DB_PATH.exists():
        print("No Angel One data stored.")
        return 0
    rows = Store().summary()
    print(f"{DB_PATH}: {len(rows)} symbols")
    for symbol, count, first, last in rows:
        print(f"  {symbol:<12} {count:>5} candles  {first} to {last}")
    return 0


def delete(yes: bool) -> int:
    if not DB_PATH.exists():
        print("No Angel One data stored.")
        return 0
    if not yes and input(f"Delete {DB_PATH} and everything in it? Type yes: ").strip().lower() != "yes":
        print("Nothing deleted.")
        return 1
    for path in delete_local_data():
        print(f"Deleted {path}")
    return 0


def delete_plan(yes: bool) -> int:
    from ..web.plan_store import PLAN_PATH, SAMPLE_PLAN_PATH

    paths = [p for p in (PLAN_PATH, SAMPLE_PLAN_PATH) if p.exists()]
    if not paths:
        print("No plan stored.")
        return 0
    names = " and ".join(str(p) for p in paths)
    if not yes and input(f"Delete {names}: your plan's figures and SIP records? Type yes: ").strip().lower() != "yes":
        print("Nothing deleted.")
        return 1
    for path in paths:
        path.unlink()
        print(f"Deleted {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tradeguide.data", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    get = commands.add_parser("fetch", help="download missing daily candles")
    get.add_argument("--former-members", action="store_true", help="past Nifty 50 members, development period only")
    get.add_argument("--for-final-test", action="store_true",
                     help="with --former-members: also the untouched period (only right before the final test)")
    commands.add_parser("fetch-intraday", help="download 15-minute candles for the development period")
    commands.add_parser("status", help="show what is stored")
    remove = commands.add_parser("delete", help="delete all stored Angel One data")
    remove.add_argument("--yes", action="store_true", help="do not ask first")
    remove.add_argument("--plan", action="store_true", help="delete your plan's figures and SIP records instead")
    args = parser.parse_args(argv)
    if args.command == "fetch":
        return fetch(former=args.former_members, for_final=args.for_final_test)
    if args.command == "fetch-intraday":
        return fetch(intraday=True)
    if args.command == "status":
        return status()
    return delete_plan(args.yes) if args.plan else delete(args.yes)


if __name__ == "__main__":
    sys.exit(main())
