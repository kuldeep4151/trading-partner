"""The two entry patterns: breakout and hammer at support.

Each detector looks at one completed daily candle (day t) and the days before
it. It returns None when the pattern itself is absent, or a Signal that lists
every rule it checked. Only a Signal whose checks all pass may be acted on.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .backtest.costs import round_trip_charges
from .indicators import average_volume_before, rsi, sma
from .levels import Level, resistance_levels, support_levels
from .risk import Sizing, highest_buy_price, round_to_tick, rupees, size_position
from .settings import BreakoutSettings, HammerSettings, Settings

BREAKOUT = "breakout"
HAMMER = "hammer"


@dataclass(frozen=True)
class RuleCheck:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class Signal:
    symbol: str
    pattern: str
    signal_date: pd.Timestamp
    level: Level
    trigger: float  # buy only when price goes above this
    max_buy: float  # highest allowed buy price, also the limit price
    stop: float
    quantity: int
    planned_loss: float  # loss at the stop if bought at max_buy, before charges
    tick_size: float
    cancel_if_stop_hit_first: bool
    checks: tuple[RuleCheck, ...]
    disproved_if: str

    @property
    def ok(self) -> bool:
        return all(check.passed for check in self.checks)

    @property
    def failed_checks(self) -> list[str]:
        return [check.name for check in self.checks if not check.passed]


def breakout_indicators(candles: pd.DataFrame, s: BreakoutSettings) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "rsi": rsi(candles["close"], s.rsi_period),
            "trend_average": sma(candles["close"], s.trend_average_days),
            "average_volume": average_volume_before(candles["volume"], s.volume_average_days),
        }
    )


def detect_breakout(
    candles: pd.DataFrame,
    t: int,
    settings: Settings,
    symbol: str,
    tick_size: float,
    indicators: pd.DataFrame | None = None,
) -> Signal | None:
    """A close above resistance on day t, with the volume, RSI and trend filters checked."""
    s = settings.breakout
    day = candles.iloc[t]
    crossed = [lv for lv in resistance_levels(candles, t, settings.levels) if lv.price < day.close]
    if not crossed:
        return None
    level = max(crossed, key=lambda lv: lv.price)
    if indicators is None:
        indicators = breakout_indicators(candles, s)
    ind = indicators.iloc[t]

    trigger = round_to_tick(day.high, tick_size)
    stop = round_to_tick(level.price * (1 - s.stop_below_resistance_pct / 100), tick_size, "down")
    max_buy = highest_buy_price(trigger, settings.entry.max_above_trigger_pct, tick_size)
    sizing = size_position(max_buy, stop, settings.risk)

    checks = (
        _level_check("Resistance", level, settings),
        RuleCheck("Close above resistance", True, f"Closed at {rupees(day.close)}, above resistance at {rupees(level.price)}."),
        _volume_check(day.volume, ind.average_volume, s),
        _rsi_check(ind.rsi, s),
        _trend_check(day.close, ind.trend_average, s),
        _quantity_check(sizing, max_buy, stop, settings),
    ) + _revision_checks(sizing, max_buy, stop, settings)
    disproved_if = (
        f"A fall to the stop at {rupees(stop)}, {s.stop_below_resistance_pct:g}% below the old resistance "
        f"at {rupees(level.price)}, means the breakout failed."
    )
    return Signal(
        symbol, BREAKOUT, day.date, level, trigger, max_buy, stop, sizing.quantity, sizing.planned_loss,
        tick_size, s.cancel_if_stop_hit_first, checks, disproved_if,
    )


@dataclass(frozen=True)
class HammerShape:
    ok: bool
    body: float
    lower_wick: float
    upper_wick: float


def hammer_shape(open_: float, high: float, low: float, close: float, s: HammerSettings) -> HammerShape:
    """Lower wick at least 2× the body and upper wick no larger than the body.

    A candle with no range at all (high equal to low) is not a hammer.
    """
    body = round(abs(close - open_), 6)
    lower = round(min(open_, close) - low, 6)
    upper = round(high - max(open_, close), 6)
    ok = (
        high > low
        and lower >= round(s.min_lower_wick_to_body * body, 6)
        and upper <= round(s.max_upper_wick_to_body * body, 6)
    )
    return HammerShape(ok, body, lower, upper)


def detect_hammer(
    candles: pd.DataFrame,
    t: int,
    settings: Settings,
    symbol: str,
    tick_size: float,
) -> Signal | None:
    """A hammer on day t, checked against the support closest to its low."""
    s = settings.hammer
    day = candles.iloc[t]
    shape = hammer_shape(day.open, day.high, day.low, day.close, s)
    if not shape.ok:
        return None
    supports = support_levels(candles, t, settings.levels)
    if not supports:
        return None
    level = min(supports, key=lambda lv: abs(day.low - lv.price))
    distance_pct = abs(day.low - level.price) / level.price * 100

    trigger = round_to_tick(day.high, tick_size)
    stop = round_to_tick(day.low * (1 - s.stop_below_low_pct / 100), tick_size, "down")
    max_buy = highest_buy_price(trigger, settings.entry.max_above_trigger_pct, tick_size)
    sizing = size_position(max_buy, stop, settings.risk)

    checks = (
        _level_check("Support", level, settings),
        RuleCheck("Hammer shape", True, _shape_detail(shape, s)),
        RuleCheck(
            "Near support",
            round(distance_pct, 6) <= s.max_distance_from_support_pct,
            f"Low of {rupees(day.low)} is {distance_pct:.2f}% from support at {rupees(level.price)} "
            f"(needs within {s.max_distance_from_support_pct:g}%).",
        ),
        _quantity_check(sizing, max_buy, stop, settings),
    ) + _revision_checks(sizing, max_buy, stop, settings)
    disproved_if = (
        f"A fall to the stop at {rupees(stop)}, just below the hammer's low of {rupees(day.low)}, "
        f"means support at {rupees(level.price)} did not hold."
    )
    return Signal(
        symbol, HAMMER, day.date, level, trigger, max_buy, stop, sizing.quantity, sizing.planned_loss,
        tick_size, s.cancel_if_stop_hit_first, checks, disproved_if,
    )


def _level_check(name: str, level: Level, settings: Settings) -> RuleCheck:
    lv = settings.levels
    return RuleCheck(
        name,
        True,
        f"{rupees(level.price)} touched {level.touches} times in the last {lv.lookback_days} days, "
        f"all within {lv.touch_tolerance_pct:g}% of one another.",
    )


def _volume_check(volume: float, average: float, s: BreakoutSettings) -> RuleCheck:
    if pd.isna(average) or average == 0:
        return RuleCheck("Volume", False, f"Not enough history for a {s.volume_average_days}-day average volume.")
    ratio = volume / average
    return RuleCheck(
        "Volume",
        round(ratio, 6) >= s.min_volume_ratio,
        f"Volume was {ratio:.2f}× its {s.volume_average_days}-day average (needs at least {s.min_volume_ratio:g}×).",
    )


def _rsi_check(value: float, s: BreakoutSettings) -> RuleCheck:
    if pd.isna(value):
        return RuleCheck("RSI", False, f"Not enough history for RSI({s.rsi_period}).")
    return RuleCheck("RSI", value < s.rsi_max, f"RSI({s.rsi_period}) is {value:.1f} (needs below {s.rsi_max:g}).")


def _trend_check(close: float, average: float, s: BreakoutSettings) -> RuleCheck:
    if pd.isna(average):
        return RuleCheck("Trend", False, f"Not enough history for a {s.trend_average_days}-day average.")
    return RuleCheck(
        "Trend",
        close > average,
        f"Closed at {rupees(close)}; the {s.trend_average_days}-day average is {rupees(average)} "
        "(needs the close above it).",
    )


def _quantity_check(sizing: Sizing, max_buy: float, stop: float, settings: Settings) -> RuleCheck:
    risk = settings.risk
    if sizing.quantity == 0:
        if sizing.by_risk == 0:
            detail = (
                f"The stop at {rupees(stop)} is {rupees(max_buy - stop)} below the highest buy price "
                f"{rupees(max_buy)}, so even 1 share risks more than {rupees(risk.risk_per_trade)}."
            )
        else:
            detail = f"One share at {rupees(max_buy)} costs more than the {rupees(risk.money_per_trade)} money-per-trade limit."
        return RuleCheck("Quantity", False, detail)
    detail = (
        f"{sizing.quantity} shares. Bought at the highest allowed price {rupees(max_buy)} and sold at the stop "
        f"{rupees(stop)}, the loss is {rupees(sizing.planned_loss)} before charges, within {rupees(risk.risk_per_trade)}."
    )
    if sizing.capped_by_money:
        detail += f" Reduced from {sizing.by_risk} shares by the {rupees(risk.money_per_trade)} money-per-trade limit."
    return RuleCheck("Quantity", True, detail)


def _revision_checks(sizing: Sizing, max_buy: float, stop: float, settings: Settings) -> tuple[RuleCheck, ...]:
    """Checks added by the pre-registered revisions; none while they are switched off."""
    r = settings.revision
    if not r.charges_filter:
        return ()
    if sizing.quantity == 0 or sizing.planned_loss <= 0:
        return (RuleCheck("Charges vs risk", False, "No quantity, so the charges cannot be weighed against the risk."),)
    q = sizing.quantity
    charges = round_trip_charges(q * max_buy, q * stop, settings.costs).total
    share = charges / sizing.planned_loss * 100
    return (
        RuleCheck(
            "Charges vs risk",
            round(share, 6) <= r.max_charges_to_risk_pct,
            f"Estimated charges {rupees(charges)} are {share:.1f}% of the planned loss {rupees(sizing.planned_loss)} "
            f"(needs at most {r.max_charges_to_risk_pct:g}%).",
        ),
    )


def _shape_detail(shape: HammerShape, s: HammerSettings) -> str:
    if shape.body == 0:
        return f"No body: a lower wick of {rupees(shape.lower_wick)} and no upper wick."
    return (
        f"Lower wick is {shape.lower_wick / shape.body:.1f}× the body (needs at least {s.min_lower_wick_to_body:g}×); "
        f"upper wick is {shape.upper_wick / shape.body:.1f}× the body (needs at most {s.max_upper_wick_to_body:g}×)."
    )
