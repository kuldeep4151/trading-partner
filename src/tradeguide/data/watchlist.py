"""The watchlist: the Nifty 50 list downloaded from niftyindices.com.

Save the file as config/nifty50.csv. Its columns are Company Name, Industry,
Symbol, Series and ISIN Code; only the Symbol column is required.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from ..settings import PROJECT_ROOT

WATCHLIST_PATH = PROJECT_ROOT / "config" / "nifty50.csv"


class WatchlistError(ValueError):
    pass


@dataclass(frozen=True)
class WatchItem:
    symbol: str
    company: str
    isin: str


def load_watchlist(path: Path | str = WATCHLIST_PATH) -> list[WatchItem]:
    path = Path(path)
    if not path.exists():
        raise WatchlistError(
            f"{path} does not exist. Download the Nifty 50 list (CSV) from niftyindices.com "
            "and save it under that name."
        )
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]
    if not rows or "Symbol" not in rows[0]:
        raise WatchlistError(f"{path} has no Symbol column. Is it the niftyindices.com list?")
    items = [
        WatchItem(row["Symbol"], row.get("Company Name", ""), row.get("ISIN Code", ""))
        for row in rows
        if row["Symbol"] and row.get("Series", "EQ") == "EQ"
    ]
    symbols = [item.symbol for item in items]
    repeated = sorted({s for s in symbols if symbols.count(s) > 1})
    if repeated:
        raise WatchlistError(f"{path} lists these symbols more than once: {', '.join(repeated)}")
    return sorted(items, key=lambda item: item.symbol)
