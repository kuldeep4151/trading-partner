"""Manage the local Angel One price history.

    python -m tradeguide.data fetch     download missing daily candles for the watchlist
    python -m tradeguide.data status    show what is stored
    python -m tradeguide.data delete    delete all stored Angel One data

fetch reads your login from config/secrets.toml. It never prints it.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime

from ..settings import load_settings
from .history import fetch_history, last_completed_day
from .instruments import NIFTY_50_INDEX, download_master, find_equities
from .secrets import SecretsError, load_secrets
from .smartapi import SmartApi, SmartApiError
from .store import DB_PATH, FetchRunning, Store, delete_local_data, fetch_lock
from .watchlist import WatchlistError, load_watchlist


def fetch() -> int:
    try:
        with fetch_lock():
            return _fetch()
    except FetchRunning as error:
        print(error)
        return 1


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tradeguide.data", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("fetch", help="download missing daily candles")
    commands.add_parser("status", help="show what is stored")
    remove = commands.add_parser("delete", help="delete all stored Angel One data")
    remove.add_argument("--yes", action="store_true", help="do not ask first")
    args = parser.parse_args(argv)
    if args.command == "fetch":
        return fetch()
    if args.command == "status":
        return status()
    return delete(args.yes)


if __name__ == "__main__":
    sys.exit(main())
