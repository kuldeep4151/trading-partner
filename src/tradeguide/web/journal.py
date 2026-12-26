"""The journal: every signal shown, skipped or bought, every trade you report, every
trade idea you check and every review of your losses.

Kept in data/ (git-ignored), readable by you alone. Sample sessions use their
own file so made-up trades never mix with real ones.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from ..data.store import DATA_DIR

JOURNAL_PATH = DATA_DIR / "journal.sqlite"
SAMPLE_JOURNAL_PATH = DATA_DIR / "journal-sample.sqlite"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS signals (
    id TEXT PRIMARY KEY, symbol TEXT NOT NULL, pattern TEXT NOT NULL, signal_date TEXT NOT NULL,
    trigger REAL NOT NULL, max_buy REAL NOT NULL, stop REAL NOT NULL, quantity INTEGER NOT NULL,
    status TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT, signal_id TEXT NOT NULL, symbol TEXT NOT NULL,
    quantity INTEGER NOT NULL, buy_price REAL NOT NULL, stop REAL NOT NULL, target REAL NOT NULL,
    bought_at TEXT NOT NULL, sold_price REAL, sold_at TEXT, net REAL, reason TEXT
);
CREATE TABLE IF NOT EXISTS acks (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reviews (at TEXT NOT NULL, note TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS checks (
    at TEXT NOT NULL, symbol TEXT NOT NULL, source TEXT NOT NULL, buy_price REAL NOT NULL, stop REAL NOT NULL,
    quantity INTEGER NOT NULL, verdict TEXT NOT NULL, failed TEXT NOT NULL
);
"""

# Signal statuses
SHOWN, SKIPPED, BOUGHT, CANCELLED, EXPIRED = "shown", "skipped", "bought", "cancelled", "expired"


@dataclass(frozen=True)
class Holding:
    trade_id: int
    signal_id: str
    symbol: str
    quantity: int
    buy_price: float
    stop: float
    target: float
    bought_at: datetime

    @property
    def open_risk(self) -> float:
        return max(0.0, self.quantity * (self.buy_price - self.stop))


class Journal:
    def __init__(self, path: Path | str = JOURNAL_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path.touch(mode=0o600, exist_ok=True)
        os.chmod(self.path, 0o600)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript(_SCHEMA)

    def _db(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    # --- signals ---------------------------------------------------------

    def note_signal(self, signal_id: str, symbol: str, pattern: str, signal_date: date, trigger: float,
                    max_buy: float, stop: float, quantity: int, now: datetime) -> None:
        """Record a signal the first time it is shown. Later calls keep its status."""
        with closing(self._db()) as db, db:
            db.execute(
                "INSERT OR IGNORE INTO signals VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?)",
                (signal_id, symbol, pattern, signal_date.isoformat(), trigger, max_buy, stop, quantity, SHOWN,
                 now.isoformat(timespec="seconds")),
            )

    def set_status(self, signal_id: str, status: str, now: datetime, note: str = "") -> None:
        with closing(self._db()) as db, db:
            db.execute("UPDATE signals SET status = ?, note = ?, updated = ? WHERE id = ?",
                       (status, note, now.isoformat(timespec="seconds"), signal_id))

    def status(self, signal_id: str) -> str | None:
        with closing(self._db()) as db:
            row = db.execute("SELECT status FROM signals WHERE id = ?", (signal_id,)).fetchone()
        return row[0] if row else None

    def signals(self) -> list[dict]:
        with closing(self._db()) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("SELECT * FROM signals ORDER BY signal_date DESC, symbol").fetchall()
        return [dict(r) for r in rows]

    # --- trades ----------------------------------------------------------

    def record_buy(self, signal_id: str, symbol: str, quantity: int, price: float, stop: float, target: float,
                   now: datetime) -> int:
        with closing(self._db()) as db, db:
            cur = db.execute(
                "INSERT INTO trades (signal_id, symbol, quantity, buy_price, stop, target, bought_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (signal_id, symbol, quantity, price, stop, target, now.isoformat(timespec="seconds")),
            )
            db.execute("UPDATE signals SET status = ?, updated = ? WHERE id = ?",
                       (BOUGHT, now.isoformat(timespec="seconds"), signal_id))
            return int(cur.lastrowid)

    def record_sell(self, trade_id: int, price: float, net: float, reason: str, now: datetime) -> None:
        with closing(self._db()) as db, db:
            db.execute("UPDATE trades SET sold_price = ?, sold_at = ?, net = ?, reason = ? WHERE id = ? AND sold_at IS NULL",
                       (price, now.isoformat(timespec="seconds"), net, reason, trade_id))

    def holdings(self) -> list[Holding]:
        with closing(self._db()) as db:
            rows = db.execute(
                "SELECT id, signal_id, symbol, quantity, buy_price, stop, target, bought_at FROM trades "
                "WHERE sold_at IS NULL ORDER BY bought_at"
            ).fetchall()
        return [Holding(r[0], r[1], r[2], r[3], r[4], r[5], r[6], datetime.fromisoformat(r[7])) for r in rows]

    def trades(self) -> list[dict]:
        """Every trade, open and closed, oldest first."""
        with closing(self._db()) as db:
            db.row_factory = sqlite3.Row
            return [dict(r) for r in db.execute("SELECT * FROM trades ORDER BY bought_at").fetchall()]

    def closed_trades(self) -> list[dict]:
        with closing(self._db()) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("SELECT * FROM trades WHERE sold_at IS NOT NULL ORDER BY sold_at DESC").fetchall()
        return [dict(r) for r in rows]

    def losses_on(self, day: date) -> float:
        """Losses of trades sold on `day`, after charges. Gains do not offset them."""
        return sum(max(0.0, -(t["net"] or 0.0)) for t in self.closed_trades() if t["sold_at"][:10] == day.isoformat())

    def net_since_review(self) -> float:
        return sum(t["net"] or 0.0 for t in self._since_review())

    def loss_streak(self) -> int:
        """Losing trades in a row, after charges, among those sold since your last review."""
        streak = 0
        for trade in self._since_review():  # newest first
            if (trade["net"] or 0.0) >= 0:
                break
            streak += 1
        return streak

    def last_sale_day(self) -> date | None:
        trades = self.closed_trades()
        return datetime.fromisoformat(trades[0]["sold_at"]).date() if trades else None

    def _since_review(self) -> list[dict]:
        reviewed_at = self.ack("reviewed_at") or ""
        return [t for t in self.closed_trades() if t["sold_at"] > reviewed_at]

    # --- reviews and checks ----------------------------------------------

    def record_review(self, note: str, now: datetime) -> None:
        """A review of your losses. Trades sold before it stop counting toward the pauses."""
        at = now.isoformat(timespec="seconds")
        with closing(self._db()) as db, db:
            db.execute("INSERT INTO reviews VALUES (?, ?)", (at, note))
            db.execute("INSERT OR REPLACE INTO acks VALUES ('reviewed_at', ?)", (at,))

    def reviews(self) -> list[dict]:
        with closing(self._db()) as db:
            db.row_factory = sqlite3.Row
            return [dict(r) for r in db.execute("SELECT * FROM reviews ORDER BY at DESC").fetchall()]

    def record_check(self, symbol: str, source: str, buy_price: float, stop: float, quantity: int, verdict: str,
                     failed: list[str], now: datetime) -> None:
        with closing(self._db()) as db, db:
            db.execute("INSERT INTO checks VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (now.isoformat(timespec="seconds"), symbol, source, buy_price, stop, quantity, verdict,
                        ", ".join(failed)))

    def checks(self, limit: int | None = 10) -> list[dict]:
        """Trade checks, newest first; all of them with limit=None."""
        with closing(self._db()) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("SELECT * FROM checks ORDER BY rowid DESC LIMIT ?", (-1 if limit is None else limit,)).fetchall()
        return [dict(r) for r in rows]

    # --- acknowledgements --------------------------------------------------

    def ack(self, key: str) -> str | None:
        with closing(self._db()) as db:
            row = db.execute("SELECT value FROM acks WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def set_ack(self, key: str, value: str) -> None:
        with closing(self._db()) as db, db:
            db.execute("INSERT OR REPLACE INTO acks VALUES (?, ?)", (key, value))
