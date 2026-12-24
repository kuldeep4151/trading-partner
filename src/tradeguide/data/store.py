"""Local SQLite store for instruments and daily candles.

The database lives in data/ (git-ignored). The folder is readable by you alone
(0700) and so is the file (0600). delete_local_data() removes it all.
Candles are stored exactly as Angel One sent them, unadjusted.
"""

from __future__ import annotations

import fcntl
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable

import pandas as pd

from ..candles import COLUMNS
from ..settings import PROJECT_ROOT
from .instruments import Instrument
from .smartapi import Candle, IntradayCandle

DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "market.sqlite"
LOCK_PATH = DATA_DIR / "fetch.lock"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS instruments (
    symbol TEXT PRIMARY KEY, token TEXT NOT NULL, exchange TEXT NOT NULL,
    name TEXT NOT NULL, tick_size REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS candles (
    symbol TEXT NOT NULL, date TEXT NOT NULL,
    open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL, volume REAL NOT NULL,
    PRIMARY KEY (symbol, date)
);
-- The date range already asked for, so days before a listing are not asked for again.
CREATE TABLE IF NOT EXISTS fetched (
    symbol TEXT PRIMARY KEY, first_date TEXT NOT NULL, last_date TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS candles_15m (
    symbol TEXT NOT NULL, time TEXT NOT NULL,
    open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL, volume REAL NOT NULL,
    PRIMARY KEY (symbol, time)
);
CREATE TABLE IF NOT EXISTS fetched_15m (
    symbol TEXT PRIMARY KEY, first_date TEXT NOT NULL, last_date TEXT NOT NULL
);
"""

INTRADAY_COLUMNS = ["time", "open", "high", "low", "close", "volume"]


class Store:
    def __init__(self, path: Path | str = DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.path.parent, 0o700)
        self.path.touch(mode=0o600, exist_ok=True)
        os.chmod(self.path, 0o600)
        with closing(self._connect()) as db, db:
            db.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def save_instruments(self, instruments: Iterable[Instrument]) -> None:
        with closing(self._connect()) as db, db:
            db.executemany(
                "INSERT OR REPLACE INTO instruments VALUES (?, ?, ?, ?, ?)",
                [(i.symbol, i.token, i.exchange, i.name, i.tick_size) for i in instruments],
            )

    def instruments(self) -> dict[str, Instrument]:
        with closing(self._connect()) as db:
            rows = db.execute("SELECT symbol, token, exchange, name, tick_size FROM instruments").fetchall()
        return {row[0]: Instrument(*row) for row in sorted(rows)}

    def save_candles(self, symbol: str, candles: Iterable[Candle]) -> int:
        rows = [(symbol, c.date.isoformat(), c.open, c.high, c.low, c.close, c.volume) for c in candles]
        with closing(self._connect()) as db, db:
            db.executemany("INSERT OR REPLACE INTO candles VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        return len(rows)

    def candles(self, symbol: str) -> pd.DataFrame:
        """Stored candles for one symbol, oldest first, unadjusted and unchecked."""
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT date, open, high, low, close, volume FROM candles WHERE symbol = ? ORDER BY date", (symbol,)
            ).fetchall()
        frame = pd.DataFrame(rows, columns=COLUMNS)
        frame["date"] = pd.to_datetime(frame["date"])
        return frame

    def save_intraday(self, symbol: str, candles: Iterable[IntradayCandle]) -> int:
        rows = [(symbol, c.time.isoformat(sep=" ", timespec="minutes"), c.open, c.high, c.low, c.close, c.volume) for c in candles]
        with closing(self._connect()) as db, db:
            db.executemany("INSERT OR REPLACE INTO candles_15m VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        return len(rows)

    def intraday(self, symbol: str, start: date | None = None, end: date | None = None) -> pd.DataFrame:
        """Stored 15-minute candles for one symbol, oldest first, between start and end (both included)."""
        query = "SELECT time, open, high, low, close, volume FROM candles_15m WHERE symbol = ?"
        args: list = [symbol]
        if start is not None:
            query += " AND time >= ?"
            args.append(start.isoformat())
        if end is not None:
            query += " AND time < ?"
            args.append((end + timedelta(days=1)).isoformat())
        with closing(self._connect()) as db:
            rows = db.execute(query + " ORDER BY time", args).fetchall()
        frame = pd.DataFrame(rows, columns=INTRADAY_COLUMNS)
        frame["time"] = pd.to_datetime(frame["time"])
        return frame

    def intraday_first_day(self) -> date | None:
        """The earliest day with any stored 15-minute candle."""
        with closing(self._connect()) as db:
            row = db.execute("SELECT MIN(time) FROM candles_15m").fetchone()
        return date.fromisoformat(row[0][:10]) if row and row[0] else None

    def record_fetch(self, symbol: str, first: date, last: date, table: str = "fetched") -> None:
        with closing(self._connect()) as db, db:
            db.execute(f"INSERT OR REPLACE INTO {_fetch_table(table)} VALUES (?, ?, ?)", (symbol, first.isoformat(), last.isoformat()))

    def fetched_range(self, symbol: str, table: str = "fetched") -> tuple[date, date] | None:
        with closing(self._connect()) as db:
            row = db.execute(f"SELECT first_date, last_date FROM {_fetch_table(table)} WHERE symbol = ?", (symbol,)).fetchone()
        return (date.fromisoformat(row[0]), date.fromisoformat(row[1])) if row else None

    def summary(self) -> list[tuple[str, int, str | None, str | None]]:
        """(symbol, candle count, first date, last date) for every stored symbol."""
        with closing(self._connect()) as db:
            return db.execute(
                "SELECT symbol, COUNT(*), MIN(date), MAX(date) FROM candles GROUP BY symbol ORDER BY symbol"
            ).fetchall()


def _fetch_table(table: str) -> str:
    if table not in ("fetched", "fetched_15m"):
        raise ValueError(f"unknown fetch table {table!r}")
    return table


class FetchRunning(RuntimeError):
    """Another fetch holds the lock. Two at once would break Angel One's rate limits."""


@contextmanager
def fetch_lock(path: Path | str = LOCK_PATH):
    """Hold an exclusive lock for one fetch. The operating system releases it if the process dies."""
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(path, "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise FetchRunning("Another fetch is already running. Wait for it to finish.") from None
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def delete_local_data(path: Path | str = DB_PATH) -> list[Path]:
    """Delete the database and its journal files. Returns what was removed."""
    path = Path(path)
    removed = []
    extras = [path.with_name(path.name + suffix) for suffix in ("-wal", "-shm", "-journal")]
    for candidate in (path, *extras, path.with_name(LOCK_PATH.name)):
        if candidate.exists():
            candidate.unlink()
            removed.append(candidate)
    return removed
