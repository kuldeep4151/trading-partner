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


def find_equities(rows: Iterable[dict], symbols: Iterable[str]) -> tuple[list[Instrument], list[str]]:
    """The NSE equity instrument for each symbol, and the symbols not found."""
    wanted = {f"{symbol}-EQ": symbol for symbol in symbols}
    found: dict[str, Instrument] = {}
    for row in rows:
        symbol = wanted.get(row.get("symbol", ""))
        if symbol is None or row.get("exch_seg") != "NSE":
            continue
        tick = float(row.get("tick_size") or 0) / 100
        if tick <= 0:
            continue
        found[symbol] = Instrument(symbol, str(row["token"]), "NSE", str(row.get("name", symbol)), tick)
    missing = sorted(set(wanted.values()) - set(found))
    return [found[s] for s in sorted(found)], missing
