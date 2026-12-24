"""Situation-based decision logic (docs/spec.md; readings in docs/decisions.md).

The stock's situation decides which setups may be used. For each day that has
a setup's trigger candle in the right place, every check is run and recorded,
in the spec's order:

1. Safety: results and RBI dates (spread is live only).
2. Market: Nifty 50 above its 200-day average.
3. Situation: Downtrend, Uptrend, Range or Unclear, and whether it allows the setup.
4. Setup and confirmation.
5. Levels: ATR stop, round numbers, room to the next resistance, quantity.

The first failing check is the reason a signal is rejected. Entry timing (step
6) needs prices after the signal and lives in the backtest and live code.
Missing data fails the check that needs it. This module only reads candles up
to the signal day.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from .indicators import (
    adx,
    atr,
    average_volume_before,
    bollinger_width,
    ema,
    macd,
    rsi,
    sma,
    squeeze,
    swing_points,
    weekly_uptrend,
)
from .levels import SUPPORT, Level, resistance_levels, support_levels
from .patterns import RuleCheck, Signal, hammer_shape
from .risk import highest_buy_price, round_to_tick, rupees, size_position
from .settings import PROJECT_ROOT, Settings

EVENTS_DIR = PROJECT_ROOT / "config" / "events"
# A dates file covers a day if it lists a date within this many days of it. Results
# come every quarter, so a longer gap means the file is missing that period.
EVENT_COVERAGE_DAYS = 100

DOWNTREND, UPTREND, RANGE, UNCLEAR = "downtrend", "uptrend", "range", "unclear"
BREAKOUT, PULLBACK, BOUNCE = "situation breakout", "pullback", "range bounce"
ALLOWED = {UPTREND: {BREAKOUT, PULLBACK}, RANGE: {BOUNCE}, DOWNTREND: set(), UNCLEAR: set()}

# Check names, in order. The funnel report counts the first failure among these.
CHECK_ORDER = (
    "Results not due",
    "No RBI decision due",
    "Bid-ask spread",
    "Market above its average",
    "Situation allows the setup",
    "Trigger candle",
    "Retracement zone",
    "Volume",
    "RSI",
    "MACD",
    "Squeeze",
    "No bearish candle at resistance",
    "Room to the next resistance",
    "Quantity",
)


@dataclass(frozen=True)
class Events:
    """Event dates from config/events/. None means there is no file.

    results: past and upcoming results announcement dates per share, supplied by you.
    rbi: scheduled RBI policy decisions (unscheduled ones are kept apart and never block).
    """

    results: dict[str, tuple[date, ...]] | None
    rbi: tuple[date, ...] | None
    rbi_unscheduled: tuple[date, ...] = ()
    # Scheduled decisions later moved: (date, first signal day that no longer sees it).
    rbi_superseded: tuple[tuple[date, date], ...] = ()

    def rbi_as_known_on(self, day: date) -> tuple[date, ...] | None:
        """Scheduled RBI decision dates as they were known on `day`, so a later change is never seen early."""
        if self.rbi is None:
            return None
        return tuple(sorted(self.rbi + tuple(d for d, cutoff in self.rbi_superseded if day < cutoff)))

    @property
    def complete(self) -> bool:
        return self.results is not None and self.rbi is not None


def load_events(folder: Path | str = EVENTS_DIR) -> Events:
    """config/events/results.csv (symbol,date) and config/events/rbi.csv (date,scheduled,label,source)."""
    folder = Path(folder)
    results = rbi = None
    unscheduled: tuple[date, ...] = ()
    if (folder / "results.csv").exists():
        found: dict[str, list[date]] = {}
        with open(folder / "results.csv", newline="") as f:
            for row in csv.DictReader(f):
                found.setdefault(row["symbol"].strip(), []).append(date.fromisoformat(row["date"].strip()))
        results = {k: tuple(sorted(v)) for k, v in found.items()}
    if (folder / "rbi.csv").exists():
        with open(folder / "rbi.csv", newline="") as f:
            rows = list(csv.DictReader(f))
        kind = lambda r: r.get("scheduled", "yes").strip()
        rbi = tuple(sorted(date.fromisoformat(r["date"]) for r in rows if kind(r) == "yes"))
        unscheduled = tuple(sorted(date.fromisoformat(r["date"]) for r in rows if kind(r) == "no"))
        superseded = tuple(sorted(
            (date.fromisoformat(r["date"]), date.fromisoformat(r["blocks_signals_before"]))
            for r in rows if kind(r) == "superseded"
        ))
        return Events(results, rbi, unscheduled, superseded)
    return Events(results, rbi, unscheduled)


class Context:
    """Indicators for one share, computed once. Each value on day t uses days up to t only."""

    def __init__(self, candles: pd.DataFrame, settings: Settings):
        s = settings.situation
        self.candles = candles
        self.settings = settings
        self.dates = candles["date"]
        self.open = candles["open"].to_numpy(dtype=float)
        self.high = candles["high"].to_numpy(dtype=float)
        self.low = candles["low"].to_numpy(dtype=float)
        self.close = candles["close"].to_numpy(dtype=float)
        self.volume = candles["volume"].to_numpy(dtype=float)
        c = candles["close"]
        self.ema_fast = ema(c, s.ema_fast_days).to_numpy()
        self.sma_mid = sma(c, s.sma_mid_days).to_numpy()
        self.sma_slow = sma(c, s.sma_slow_days).to_numpy()
        self.rsi = rsi(c, s.rsi_days).to_numpy()
        self.avg_volume = average_volume_before(candles["volume"], s.volume_average_days).to_numpy()
        line, signal_line = macd(c, s.macd_fast_days, s.macd_slow_days, s.macd_signal_days)
        self.macd, self.macd_signal = line.to_numpy(), signal_line.to_numpy()
        squeezed = squeeze(bollinger_width(c, s.bollinger_days, s.bollinger_std), s.squeeze_window_days, s.squeeze_percentile)
        self.squeeze_recent = squeezed.rolling(s.squeeze_recent_days, min_periods=1).max().fillna(0).astype(bool).to_numpy()
        self.squeeze_known = squeezed.index >= s.squeeze_window_days - 1
        self.atr = atr(candles["high"], candles["low"], c, s.atr_days).to_numpy()
        self.adx = adx(candles["high"], candles["low"], c, s.adx_days).to_numpy()
        self.weekly_ok = weekly_uptrend(candles["date"], c, s.weekly_average_weeks).to_numpy()
        self.side = s.swing_side_candles
        self.swing_highs = swing_points(self.high, self.side, highs=True)
        self.swing_lows = swing_points(self.low, self.side, highs=False)

    def known_swings(self, which: np.ndarray, t: int) -> np.ndarray:
        """Swings confirmed by the close of day t."""
        return which[which + self.side <= t]


def classify(ctx: Context, t: int) -> tuple[str, str]:
    """The stock's situation on day t, and why."""
    s = ctx.settings.situation
    if math.isnan(ctx.sma_slow[t]):
        return UNCLEAR, f"not enough history for the {s.sma_slow_days}-day average"
    highs, lows = ctx.known_swings(ctx.swing_highs, t), ctx.known_swings(ctx.swing_lows, t)
    have_structure = len(highs) >= 2 and len(lows) >= 2
    falling = have_structure and ctx.high[highs[-1]] < ctx.high[highs[-2]] and ctx.low[lows[-1]] < ctx.low[lows[-2]]
    rising = have_structure and ctx.high[highs[-1]] > ctx.high[highs[-2]] and ctx.low[lows[-1]] > ctx.low[lows[-2]]
    if ctx.close[t] < ctx.sma_slow[t]:
        return DOWNTREND, f"close {rupees(ctx.close[t])} below the {s.sma_slow_days}-day average {rupees(ctx.sma_slow[t])}"
    if falling:
        return DOWNTREND, "lower swing highs and lower swing lows"
    trend_order = ctx.ema_fast[t] > ctx.sma_mid[t] > ctx.sma_slow[t]
    adx_t = ctx.adx[t]
    if ctx.weekly_ok[t] and trend_order and rising and not math.isnan(adx_t) and adx_t >= s.adx_uptrend_min:
        return UPTREND, f"weekly trend up, averages in order, higher swings, ADX {adx_t:.1f}"
    lv = ctx.settings.levels
    if not math.isnan(adx_t) and adx_t < s.adx_range_max:
        if resistance_levels(ctx.candles, t, lv) and support_levels(ctx.candles, t, lv):
            return RANGE, f"ADX {adx_t:.1f}, support and resistance each touched at least twice"
    missing = [] if not math.isnan(adx_t) else ["ADX"]
    return UNCLEAR, "no clear trend or range" + (f" (missing {', '.join(missing)})" if missing else "")


@dataclass(frozen=True)
class Candidate:
    setup: str
    level: Level  # the level the setup works from: broken resistance, pullback level or support
    swing_high: int | None = None  # pullback only
    swing_low: int | None = None


def candidates(ctx: Context, t: int) -> list[Candidate]:
    """Setups whose trigger candle and place exist on day t, before any situation or confirmation check."""
    found = []
    lv, tol = ctx.settings.levels, ctx.settings.situation.level_tolerance_pct / 100
    crossed = [x for x in resistance_levels(ctx.candles, t, lv) if x.price < ctx.close[t]]
    if crossed:
        found.append(Candidate(BREAKOUT, max(crossed, key=lambda x: x.price)))
    if not _reversal_candle(ctx, t):
        return found
    supports = [x for x in support_levels(ctx.candles, t, lv) if abs(ctx.low[t] - x.price) <= x.price * tol]
    if supports:
        found.append(Candidate(BOUNCE, min(supports, key=lambda x: abs(ctx.low[t] - x.price))))
    highs = ctx.known_swings(ctx.swing_highs, t)
    if len(highs):
        h = int(highs[-1])
        lows_before = ctx.swing_lows[ctx.swing_lows < h]
        if len(lows_before):
            low_i = int(lows_before[-1])
            for name, price in _pullback_levels(ctx, t, h, low_i):
                if abs(ctx.low[t] - price) <= price * tol and ctx.close[t] > price:
                    found.append(Candidate(PULLBACK, Level(SUPPORT, float(price), (ctx.dates.iloc[t],)), h, low_i))
                    break
    return found


def evaluate(
    ctx: Context,
    t: int,
    cand: Candidate,
    symbol: str,
    tick: float,
    market_ok: bool | None,
    events: Events,
    live: bool = False,
) -> Signal:
    """Run every check on one candidate and return it as a Signal with all checks recorded.

    In the backtest a missing results file means the check is not tested. Live, a
    share needs a confirmed upcoming results date on file, or the buy is blocked.
    """
    st = ctx.settings
    s = st.situation
    checks: list[RuleCheck] = []
    add = lambda name, ok, detail: checks.append(RuleCheck(name, bool(ok), detail))

    add(*_results_check(events, symbol, ctx, t, s.results_block_days, live))
    rbi_dates = events.rbi_as_known_on(ctx.dates.iloc[t].date())
    add(*_event_check("No RBI decision due", rbi_dates, rbi_dates is not None, ctx, t, s.rbi_block_days,
                      "RBI policy decision"))
    add("Bid-ask spread", True, "Live only: no quote history, so not checked in the backtest.")
    if market_ok is None:
        add("Market above its average", False, "No Nifty 50 data for this day.")
    else:
        add("Market above its average", market_ok,
            f"Nifty 50 {'above' if market_ok else 'at or below'} its {s.market_average_days}-day average.")

    situation, why = classify(ctx, t)
    add("Situation allows the setup", cand.setup in ALLOWED[situation],
        f"{situation.capitalize()}: {why}. Allows {', '.join(sorted(ALLOWED[situation])) or 'no buys'}.")

    add(*_trigger_check(ctx, t, cand.setup))
    if cand.setup == PULLBACK:
        add(*_zone_check(ctx, t, cand))
    for check in _confirmations(ctx, t, cand):
        add(*check)
    add(*_bearish_check(ctx, t))

    trigger = round_to_tick(ctx.high[t], tick)
    stop, stop_detail = _stop(ctx, t, cand, tick)
    max_buy = highest_buy_price(trigger, st.entry.max_above_trigger_pct, tick)
    sizing = size_position(max_buy, stop, st.risk) if stop is not None else None
    add(*_room_check(ctx, t, trigger, max_buy, stop, stop_detail))
    if sizing is None or sizing.quantity == 0:
        add("Quantity", False, "No whole share fits the risk and money limits with this stop.")
    else:
        add("Quantity", True, f"{sizing.quantity} shares; loss at the stop {rupees(sizing.planned_loss)} "
                              f"if bought at {rupees(max_buy)}.")

    return Signal(
        symbol=symbol,
        pattern=cand.setup,
        signal_date=ctx.dates.iloc[t],
        level=cand.level,
        trigger=trigger,
        max_buy=max_buy,
        stop=stop if stop is not None else 0.0,
        quantity=sizing.quantity if sizing else 0,
        planned_loss=sizing.planned_loss if sizing else 0.0,
        tick_size=tick,
        cancel_if_stop_hit_first=True,
        checks=tuple(checks),
        disproved_if=f"A fall to the stop at {rupees(stop or 0)} means the {cand.setup} failed. {stop_detail}",
    )


def first_failure(signal: Signal) -> str | None:
    return next((c.name for c in signal.checks if not c.passed), None)


# --- pieces -----------------------------------------------------------------


def _results_check(events: Events, symbol: str, ctx: Context, t: int, days: int, live: bool):
    name = "Results not due"
    dates = events.results.get(symbol) if events.results is not None else None
    if not live and events.results is None:
        return name, True, "Not tested: no past results dates, so this result is provisional."
    if live:
        today = ctx.dates.iloc[t].date()
        if not dates or dates[-1] < today:
            return name, False, (f"No confirmed upcoming results date for {symbol} on file. "
                                 "Add it to config/events/results.csv before buying.")
    return _event_check(name, dates, True, ctx, t, days, "results announcement")


def _event_check(name, dates, have_file, ctx, t, days, what):
    if not have_file:
        return name, True, "Not checked: no dates file, so this result is provisional."
    if not dates:
        return name, False, f"No {what} dates on file: missing data."
    first_day = ctx.dates.iloc[t].date()
    last_i = min(t + days, len(ctx.dates) - 1)
    last_day = ctx.dates.iloc[last_i].date()
    margin = timedelta(days=EVENT_COVERAGE_DAYS)
    if first_day < dates[0] - margin or first_day > dates[-1] + margin:
        return name, False, f"The {what} dates file does not cover {first_day}: missing data."
    due = [d for d in dates if first_day <= d <= last_day]
    if due:
        return name, False, f"{what.capitalize()} on {due[0]}, within {days} trading days."
    return name, True, f"No {what} from {first_day} to {last_day}."


def _reversal_candle(ctx: Context, t: int) -> bool:
    shape = hammer_shape(ctx.open[t], ctx.high[t], ctx.low[t], ctx.close[t], ctx.settings.hammer)
    return shape.ok or _bullish_engulfing(ctx, t)


def _bullish_engulfing(ctx: Context, t: int) -> bool:
    if t < 1:
        return False
    return (
        ctx.close[t] > ctx.open[t]
        and ctx.close[t - 1] < ctx.open[t - 1]
        and ctx.open[t] <= ctx.close[t - 1]
        and ctx.close[t] >= ctx.open[t - 1]
    )


def _bearish_engulfing(ctx: Context, d: int) -> bool:
    if d < 1:
        return False
    return (
        ctx.close[d] < ctx.open[d]
        and ctx.close[d - 1] > ctx.open[d - 1]
        and ctx.open[d] >= ctx.close[d - 1]
        and ctx.close[d] <= ctx.open[d - 1]
    )


def _shooting_star(ctx: Context, d: int) -> bool:
    s = ctx.settings.situation
    o, h, l, c = ctx.open[d], ctx.high[d], ctx.low[d], ctx.close[d]
    body = abs(c - o)
    upper, lower = h - max(o, c), min(o, c) - l
    return h > l and upper >= s.shooting_star_upper_to_body * body and lower <= s.shooting_star_lower_to_body * body


def _pullback_levels(ctx: Context, t: int, h: int, low_i: int) -> list[tuple[str, float]]:
    """The 20 EMA, the 50 SMA and old resistance levels broken during the swing low → swing high rise."""
    out = []
    for name, value in (("20 EMA", ctx.ema_fast[t]), ("50 SMA", ctx.sma_mid[t])):
        if not math.isnan(value):
            out.append((name, float(value)))
    top_close = ctx.close[low_i + 1 : h + 1].max() if h > low_i else -math.inf
    for level in resistance_levels(ctx.candles, low_i, ctx.settings.levels):
        if level.price < top_close:
            out.append(("old resistance", level.price))
    return out


def _trigger_check(ctx: Context, t: int, setup: str):
    s = ctx.settings.situation
    rng = ctx.high[t] - ctx.low[t]
    body = abs(ctx.close[t] - ctx.open[t])
    doji = rng <= 0 or body <= rng * s.doji_body_max_pct / 100
    inside = t >= 1 and ctx.high[t] < ctx.high[t - 1] and ctx.low[t] > ctx.low[t - 1]
    if doji or inside:
        return "Trigger candle", False, f"{'A doji' if doji else 'An inside bar'} is not a trigger; wait for the next candle."
    return "Trigger candle", True, f"{setup.capitalize()} candle, not a doji or inside bar."


def _zone_check(ctx: Context, t: int, cand: Candidate):
    s = ctx.settings.situation
    top, bottom = ctx.high[cand.swing_high], ctx.low[cand.swing_low]
    move = top - bottom
    shallow, deep = top - move * s.retrace_min_pct / 100, top - move * s.retrace_max_pct / 100
    lowest = ctx.low[cand.swing_high + 1 : t + 1].min()
    ok = move > 0 and deep <= lowest <= shallow
    return ("Retracement zone", ok,
            f"Pullback low {rupees(lowest)}; the {s.retrace_min_pct:g}–{s.retrace_max_pct:g}% zone is "
            f"{rupees(deep)} to {rupees(shallow)}.")


def _confirmations(ctx: Context, t: int, cand: Candidate) -> list[tuple]:
    s = ctx.settings.situation
    out = []
    r = ctx.rsi[t]
    if cand.setup == BREAKOUT:
        avg = ctx.avg_volume[t]
        if math.isnan(avg) or avg == 0:
            out.append(("Volume", False, "Not enough history for the average volume."))
        else:
            ratio = ctx.volume[t] / avg
            out.append(("Volume", round(ratio, 6) >= s.breakout_volume_ratio,
                        f"{ratio:.2f}× the {s.volume_average_days}-day average (needs {s.breakout_volume_ratio:g}×)."))
        out.append(("RSI", not math.isnan(r) and s.breakout_rsi_min <= r <= s.breakout_rsi_max,
                    f"RSI {r:.1f} (needs {s.breakout_rsi_min:g}–{s.breakout_rsi_max:g})."))
        m, sig = ctx.macd[t], ctx.macd_signal[t]
        out.append(("MACD", not (math.isnan(m) or math.isnan(sig)) and m > sig,
                    f"MACD {m:.2f}, signal {sig:.2f} (needs MACD above)."))
        out.append(("Squeeze", bool(ctx.squeeze_known[t] and ctx.squeeze_recent[t]),
                    f"Bollinger squeeze in the last {s.squeeze_recent_days} days: "
                    f"{'yes' if ctx.squeeze_recent[t] else 'no'}."))
    elif cand.setup == PULLBACK:
        days = ctx.volume[cand.swing_high + 1 : t]
        avg = ctx.avg_volume[t]
        if len(days) == 0 or math.isnan(avg):
            out.append(("Volume", False, "Not enough days to measure the pullback volume."))
        else:
            out.append(("Volume", days.mean() < avg,
                        f"Pullback volume {days.mean():,.0f} vs {s.volume_average_days}-day average {avg:,.0f} (needs below)."))
        out.append(("RSI", not math.isnan(r) and s.pullback_rsi_min <= r <= s.pullback_rsi_max,
                    f"RSI {r:.1f} (needs {s.pullback_rsi_min:g}–{s.pullback_rsi_max:g})."))
    else:
        prev = ctx.rsi[t - 1] if t >= 1 else math.nan
        ok = not (math.isnan(r) or math.isnan(prev)) and r < s.range_rsi_max and r > prev
        out.append(("RSI", ok, f"RSI {r:.1f}, yesterday {prev:.1f} (needs below {s.range_rsi_max:g} and rising)."))
    return out


def _bearish_check(ctx: Context, t: int):
    s = ctx.settings.situation
    tol = s.level_tolerance_pct / 100
    for d in range(max(1, t - s.bearish_block_days + 1), t + 1):
        if not (_shooting_star(ctx, d) or _bearish_engulfing(ctx, d)):
            continue
        for level in resistance_levels(ctx.candles, d, ctx.settings.levels):
            if abs(ctx.high[d] - level.price) <= level.price * tol:
                kind = "shooting star" if _shooting_star(ctx, d) else "bearish engulfing"
                return ("No bearish candle at resistance", False,
                        f"A {kind} on {ctx.dates.iloc[d].date()} at resistance {rupees(level.price)}.")
    return "No bearish candle at resistance", True, f"None in the last {s.bearish_block_days} days."


def _stop(ctx: Context, t: int, cand: Candidate, tick: float) -> tuple[float | None, str]:
    s = ctx.settings.situation
    a = ctx.atr[t]
    if math.isnan(a):
        return None, "Not enough history for ATR."
    chart = cand.level.price if cand.setup == BREAKOUT else min(cand.level.price, ctx.low[t])
    raw = round_to_tick(chart - s.atr_stop_multiple * a, tick, "down")
    detail = f"Chart level {rupees(chart)} less {s.atr_stop_multiple:g} × ATR {a:.2f} = {rupees(raw)}."
    step = s.round_number_step
    round_number = math.floor(raw / step) * step
    if round_number > 0 and raw - round_number <= raw * s.round_number_zone_pct / 100:
        moved = round_to_tick(round_number - tick, tick, "down")
        detail += f" Moved below the round number {rupees(round_number)} to {rupees(moved)}."
        raw = moved
    return (raw if raw > 0 else None), detail


def _room_check(ctx: Context, t: int, trigger: float, max_buy: float, stop: float | None, stop_detail: str):
    name = "Room to the next resistance"
    if stop is None or stop >= max_buy:
        return name, False, f"No valid stop below the highest buy price. {stop_detail}"
    s = ctx.settings.situation
    risk = max_buy - stop
    above = [x.price for x in resistance_levels(ctx.candles, t, ctx.settings.levels) if x.price > trigger]
    above += [p for p in _double_tops(ctx, t) if p > trigger]
    if not above:
        return name, True, f"No resistance above {rupees(trigger)}. {stop_detail}"
    nearest = min(above)
    if nearest < max_buy:
        return name, False, f"Resistance at {rupees(nearest)} is below the highest buy price {rupees(max_buy)}. {stop_detail}"
    room = nearest - max_buy
    ok = room >= s.min_reward_risk * risk
    return (name, ok, f"Next resistance {rupees(nearest)} is {room / risk:.2f}R above {rupees(max_buy)} "
                      f"(needs {s.min_reward_risk:g}R). {stop_detail}")


def _double_tops(ctx: Context, t: int) -> list[float]:
    s = ctx.settings.situation
    tol = s.level_tolerance_pct / 100
    highs = [int(i) for i in ctx.known_swings(ctx.swing_highs, t) if i >= t - s.double_top_days]
    lows = ctx.known_swings(ctx.swing_lows, t)
    tops = []
    for a_i, a in enumerate(highs):
        for b in highs[a_i + 1 :]:
            level = max(ctx.high[a], ctx.high[b])
            if abs(ctx.high[a] - ctx.high[b]) > level * tol:
                continue
            if not ((lows > a) & (lows < b)).any():
                continue
            if b + 1 <= t and ctx.close[b + 1 : t + 1].max() > level:
                continue
            tops.append(float(level))
    return tops
