"""Your plan's figures and SIP records, kept in data/ (git-ignored) and readable by you alone.

Every save is a new row, so earlier figures are never lost. The sample session
uses its own file so made-up figures never mix with yours. Delete both with
`python -m tradeguide.data delete --plan`.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from ..data.store import DATA_DIR
from ..invest import Plan

PLAN_PATH = DATA_DIR / "plan.sqlite"
SAMPLE_PLAN_PATH = DATA_DIR / "plan-sample.sqlite"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS plans (
    saved_at TEXT NOT NULL, monthly_expenses REAL NOT NULL, emergency_fund REAL NOT NULL,
    sip_amount REAL NOT NULL, sip_day INTEGER NOT NULL, index_fund_value REAL NOT NULL, trading_money REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sips (month TEXT PRIMARY KEY, amount REAL NOT NULL, recorded_at TEXT NOT NULL);
"""
_COLUMNS = "monthly_expenses, emergency_fund, sip_amount, sip_day, index_fund_value, trading_money"


class PlanStore:
    def __init__(self, path: Path | str = PLAN_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path.touch(mode=0o600, exist_ok=True)
        os.chmod(self.path, 0o600)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript(_SCHEMA)

    def _db(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def save(self, plan: Plan, now: datetime) -> None:
        with closing(self._db()) as db, db:
            db.execute(f"INSERT INTO plans (saved_at, {_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (now.isoformat(timespec="seconds"), plan.monthly_expenses, plan.emergency_fund,
                        plan.sip_amount, plan.sip_day, plan.index_fund_value, plan.trading_money))

    def current(self) -> Plan | None:
        """The latest saved figures, or None before the first save."""
        with closing(self._db()) as db:
            row = db.execute(f"SELECT saved_at, {_COLUMNS} FROM plans ORDER BY rowid DESC LIMIT 1").fetchone()
        if row is None:
            return None
        return Plan(row[1], row[2], row[3], int(row[4]), row[5], row[6], datetime.fromisoformat(row[0]))

    def record_sip(self, month: str, amount: float, now: datetime) -> bool:
        """Record a month's installment. False if that month is already recorded."""
        with closing(self._db()) as db, db:
            cur = db.execute("INSERT OR IGNORE INTO sips VALUES (?, ?, ?)",
                             (month, amount, now.isoformat(timespec="seconds")))
            return cur.rowcount == 1

    def forget_sip(self, month: str) -> None:
        """For the sample controls only: make a month's SIP due again."""
        with closing(self._db()) as db, db:
            db.execute("DELETE FROM sips WHERE month = ?", (month,))

    def sips(self) -> list[dict]:
        with closing(self._db()) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("SELECT * FROM sips ORDER BY month DESC").fetchall()
        return [dict(r) for r in rows]

    def months(self) -> set[str]:
        return {s["month"] for s in self.sips()}
