"""Angel One's instrument list: the token and tick size for each NSE share.

The list is public, about 40 MB, and updated daily
(smartapi.angelone.in/docs, FAQ). Only the rows for the watchlist are kept.
In it an NSE share is "<SYMBOL>-EQ" and tick_size is in paise: "10.000000" is ₹0.10.
"""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass
from typing import Iterable

MASTER_URL = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"


@dataclass(frozen=True)
class Instrument:
    symbol: str  # NSE symbol, as on the Nifty 50 list
    token: str
    exchange: str
    name: str
    tick_size: float  # rupees


# The Nifty 50 index itself, for the buy-and-hold comparison. Its candles have volume 0.
NIFTY_50_INDEX = Instrument("NIFTY 50", "99926000", "NSE", "Nifty 50 index", 0.05)


def download_master(timeout: float = 120.0) -> list[dict]:
    with urllib.request.urlopen(MASTER_URL, timeout=timeout) as response:
        return json.load(response)


def find_equities(
    rows: Iterable[dict], symbols: Iterable[str], series: tuple[str, ...] = ("EQ",)
) -> tuple[list[Instrument], list[str]]:
    """The NSE equity instrument for each symbol, and the symbols not found.

    `series` lists the NSE series to accept, best first. Some former Nifty members
    now trade only in the restricted "BE" series.
    """
    wanted = {f"{symbol}-{s}": (symbol, rank) for symbol in symbols for rank, s in enumerate(series)}
    found: dict[str, Instrument] = {}
    ranks: dict[str, int] = {}
    for row in rows:
        symbol, rank = wanted.get(row.get("symbol", ""), (None, None))
        if symbol is None or row.get("exch_seg") != "NSE" or ranks.get(symbol, len(series)) <= rank:
            continue
        tick = float(row.get("tick_size") or 0) / 100
        if tick <= 0:
            continue
        found[symbol] = Instrument(symbol, str(row["token"]), "NSE", str(row.get("name", symbol)), tick)
        ranks[symbol] = rank
    missing = sorted({symbol for symbol, _ in wanted.values()} - set(found))
    return [found[s] for s in sorted(found)], missing
