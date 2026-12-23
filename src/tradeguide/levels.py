"""Support and resistance levels built from swing-point touches.

How a level is found (approved 2026-12-23, see docs/decisions.md):

- A touch is a swing high for resistance (a day whose high is above the highs of
  the days either side) or a swing low for support (a low below the lows either side).
- A swing on day i is only known once day i+1 has closed. For a signal on day t
  only swings with i+1 <= t-1 count, so nothing from day t or later is used.
- All touches in a level lie within the tolerance of one another. A resistance
  level sits at its highest touch, a support level at its lowest.
- A level is rejected if price closed beyond it since its first touch. Closes
  beyond it earlier in the window do not matter, so touches from before the most
  recent such close are dropped and the rest must still be enough.
- A level whose touches all belong to a wider level is part of that level's
  zone and is not reported on its own.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .settings import LevelSettings

RESISTANCE = "resistance"
SUPPORT = "support"


@dataclass(frozen=True)
class Level:
    kind: str
    price: float
    touch_dates: tuple[pd.Timestamp, ...]

    @property
    def touches(self) -> int:
        return len(self.touch_dates)


def resistance_levels(candles: pd.DataFrame, t: int, settings: LevelSettings) -> list[Level]:
    """Resistance levels known at the start of day t, lowest first."""
    return _levels(candles, t, settings, RESISTANCE)


def support_levels(candles: pd.DataFrame, t: int, settings: LevelSettings) -> list[Level]:
    """Support levels known at the start of day t, lowest first."""
    return _levels(candles, t, settings, SUPPORT)


def _levels(candles: pd.DataFrame, t: int, settings: LevelSettings, kind: str) -> list[Level]:
    start = t - settings.lookback_days
    if start < 0:
        return []
    resistance = kind == RESISTANCE
    prices = candles["high" if resistance else "low"].to_numpy(dtype=float)
    closes = candles["close"].to_numpy(dtype=float)
    tolerance = 1 + settings.touch_tolerance_pct / 100

    # Swing days in the window whose next candle closed before day t.
    swings = [i for i in range(max(start, 1), t - 1) if _is_swing(prices, i, resistance)]

    found: dict[float, list[int]] = {}
    for i in swings:
        level = prices[i]
        beyond = closes[start:t] > level if resistance else closes[start:t] < level
        beyond_days = np.flatnonzero(beyond) + start
        last_beyond = beyond_days[-1] if len(beyond_days) else -1
        if i <= last_beyond:
            continue
        touches = [k for k in swings if k > last_beyond and _in_band(prices[k], level, tolerance, resistance)]
        if len(touches) >= settings.min_touches:
            found[level] = touches

    zones = {
        level: touches
        for level, touches in found.items()
        if not any(set(touches) < set(other) for other in found.values())
    }
    dates = candles["date"]
    return sorted(
        (Level(kind, float(level), tuple(dates.iloc[k] for k in touches)) for level, touches in zones.items()),
        key=lambda lv: lv.price,
    )


def _is_swing(prices: np.ndarray, i: int, resistance: bool) -> bool:
    if resistance:
        return prices[i] > prices[i - 1] and prices[i] > prices[i + 1]
    return prices[i] < prices[i - 1] and prices[i] < prices[i + 1]


def _in_band(price: float, level: float, tolerance: float, resistance: bool) -> bool:
    if resistance:
        return level / tolerance <= price <= level
    return level <= price <= level * tolerance
