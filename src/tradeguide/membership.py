"""Nifty 50 membership as it stood on each day.

Built backwards from today's list (config/nifty50.csv) by undoing each change
in config/nifty50_history.csv, newest first. A change dated D is in effect from
D on: the added share is a member on D, the removed one is not.

The history comes from Wikipedia's "List of replacements since 2005" on the
NIFTY 50 page, with each row's own reference. It has not been checked against
NSE's press releases, and you have not reviewed it yet.
"""

from __future__ import annotations

import bisect
import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .settings import PROJECT_ROOT

HISTORY_PATH = PROJECT_ROOT / "config" / "nifty50_history.csv"
INDEX_SIZE = 50


@dataclass(frozen=True)
class Change:
    date: date
    added: str
    removed: str


class MembershipError(ValueError):
    pass


def load_changes(path: Path | str = HISTORY_PATH) -> list[Change]:
    with open(path, newline="") as f:
        return sorted(
            (Change(date.fromisoformat(r["date"]), r["added"].strip(), r["removed"].strip()) for r in csv.DictReader(f)),
            key=lambda c: c.date,
        )


class Membership:
    """Members on any day from today's list and the changes since a start date."""

    def __init__(self, today: set[str], changes: list[Change]):
        self.problems: list[str] = []
        members = set(today)
        if len(members) != INDEX_SIZE:
            self.problems.append(f"today's list has {len(members)} members, not {INDEX_SIZE}")
        # snapshots[k] = members in effect before changes[k] took effect (undoing newest first).
        self.dates: list[date] = []
        self.before: list[frozenset[str]] = []
        for change in sorted(changes, key=lambda c: c.date, reverse=True):
            if change.added not in members:
                self.problems.append(f"{change.date}: {change.added} was added but is not a member after that date")
            if change.removed in members:
                self.problems.append(f"{change.date}: {change.removed} was removed but is still a member after that date")
            members.discard(change.added)
            members.add(change.removed)
            if len(members) != INDEX_SIZE:
                self.problems.append(f"before {change.date}: {len(members)} members, not {INDEX_SIZE}")
            self.dates.append(change.date)
            self.before.append(frozenset(members))
        self.dates.reverse()
        self.before.reverse()
        self.today = frozenset(today)

    def on(self, day: date) -> frozenset[str]:
        """Members in effect at the close of `day`."""
        k = bisect.bisect_right(self.dates, day)  # changes dated on or before `day` are in effect
        return self.before[k] if k < len(self.before) else self.today

    def ever(self, start: date, end: date) -> set[str]:
        """Every share that was a member at some point from start to end."""
        found = set(self.on(start))
        for d, snapshot in zip(self.dates, self.before):
            if start < d <= end:
                found |= set(self.on(d))
        return found


def load_membership(today: set[str], path: Path | str = HISTORY_PATH) -> Membership:
    m = Membership(today, load_changes(path))
    if m.problems:
        raise MembershipError("; ".join(m.problems))
    return m
