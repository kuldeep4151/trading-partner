"""Adjust price history for splits and bonus issues.

The SmartAPI FAQ says history is not adjusted for corporate actions. The data
shows otherwise, with a lag: on 2026-12-24 RELIANCE's 2017 bonus and HDFCBANK's
2019 split were already adjusted, but TECHM's 1:1 bonus of 2026-11-30 was not.
An unadjusted bonus looks like a 50% crash, so every day that opens more than
GAP_LIMIT away from the previous close is checked:

- listed in config/corporate_actions.csv: that factor is used (1 means the move
  was real and nothing is adjusted);
- otherwise, if the gap matches a usual split or bonus ratio, that ratio is
  used and reported as detected, for you to check;
- otherwise the gap is unexplained and the share is left out of the backtest
  until the file says what happened.

Prices before the ex-date are multiplied by the factor and volumes divided by
it, so the latest prices stay as traded. Smaller events such as demergers of
a few percent are not detected; add them to the file by hand.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

from ..settings import PROJECT_ROOT

ACTIONS_PATH = PROJECT_ROOT / "config" / "corporate_actions.csv"
GAP_LIMIT = 0.25  # an open this far from the previous close is checked
MATCH_TOLERANCE = 0.04

# Factor = price just after / price just before.
USUAL_FACTORS = {
    1 / 2: "1:1 bonus or 2-for-1 split",
    1 / 3: "2:1 bonus or 3-for-1 split",
    2 / 3: "1:2 bonus",
    1 / 4: "3:1 bonus or 4-for-1 split",
    1 / 5: "4:1 bonus or 5-for-1 split",
    2 / 5: "3:2 bonus or 5-for-2 split",
    1 / 10: "10-for-1 split",
}


@dataclass(frozen=True)
class Adjustment:
    symbol: str
    ex_date: date
    factor: float
    source: str  # "file" or "detected"
    note: str


@dataclass(frozen=True)
class Unexplained:
    symbol: str
    date: date
    gap_pct: float


class ActionsFileError(ValueError):
    pass


def load_actions(path: Path | str = ACTIONS_PATH) -> list[Adjustment]:
    path = Path(path)
    if not path.exists():
        return []
    actions = []
    with open(path, newline="", encoding="utf-8") as f:
        for n, row in enumerate(csv.DictReader(f), start=2):
            try:
                factor = float(row["factor"])
                ex_date = date.fromisoformat(row["ex_date"].strip())
            except (KeyError, ValueError):
                raise ActionsFileError(f"{path} line {n}: needs symbol, ex_date (YYYY-MM-DD) and factor") from None
            if factor <= 0:
                raise ActionsFileError(f"{path} line {n}: factor must be above 0")
            actions.append(Adjustment(row["symbol"].strip(), ex_date, factor, "file", (row.get("note") or "").strip()))
    return actions


def adjust_candles(
    symbol: str, candles: pd.DataFrame, actions: list[Adjustment]
) -> tuple[pd.DataFrame, list[Adjustment], list[Unexplained]]:
    """Adjusted candles, the adjustments applied, and the gaps nothing explains."""
    from_file = {a.ex_date: a for a in actions if a.symbol == symbol}
    dates = [d.date() for d in candles["date"]]
    applied = [a for a in from_file.values() if a.factor != 1 and dates and dates[0] < a.ex_date <= dates[-1]]
    unexplained = []
    opens = candles["open"].to_numpy(dtype=float)
    closes = candles["close"].to_numpy(dtype=float)
    for i in range(1, len(candles)):
        if dates[i] in from_file:
            continue
        ratio = opens[i] / closes[i - 1]
        if (1 - GAP_LIMIT) <= ratio <= 1 / (1 - GAP_LIMIT):
            continue
        match = _usual_factor(ratio)
        if match is None:
            unexplained.append(Unexplained(symbol, dates[i], (ratio - 1) * 100))
        else:
            factor, note = match
            applied.append(Adjustment(symbol, dates[i], factor, "detected", note))

    adjusted = candles.copy()
    for col in ("open", "high", "low", "close", "volume"):
        adjusted[col] = adjusted[col].astype(float)
    for a in applied:
        before = adjusted["date"] < pd.Timestamp(a.ex_date)
        for col in ("open", "high", "low", "close"):
            adjusted.loc[before, col] = adjusted.loc[before, col] * a.factor
        adjusted.loc[before, "volume"] = adjusted.loc[before, "volume"] / a.factor
    return adjusted, sorted(applied, key=lambda a: a.ex_date), unexplained


def _usual_factor(ratio: float) -> tuple[float, str] | None:
    for factor, note in USUAL_FACTORS.items():
        if abs(ratio / factor - 1) <= MATCH_TOLERANCE:
            return factor, note
        if abs(ratio * factor - 1) <= MATCH_TOLERANCE:
            return 1 / factor, f"consolidation, reverse of {note}"
    return None
