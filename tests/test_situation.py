from datetime import date
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from builders import candles_from_closes, make_signal, path

from tradeguide.backtest.simulate import ExitReason, follow_exit, last_higher_swing_low
from tradeguide.indicators import adx, atr, ema, squeeze, swing_points, weekly_uptrend
from tradeguide.levels import Level
from tradeguide.situation import (
    BREAKOUT,
    DOWNTREND,
    PULLBACK,
    UPTREND,
    Candidate,
    Context,
    Events,
    _bearish_engulfing,
    _bullish_engulfing,
    _event_check,
    _room_check,
    _shooting_star,
    _stop,
    _trigger_check,
    classify,
)


def ctx_of(rows, settings, **extra):
    """A stand-in context from (open, high, low, close) rows, for the candle-shape checks."""
    o, h, l, c = (np.array(col, dtype=float) for col in zip(*rows))
    dates = pd.Series(pd.bdate_range("2026-01-05", periods=len(rows)))
    return SimpleNamespace(open=o, high=h, low=l, close=c, dates=dates, settings=settings, **extra)


# --- indicators -------------------------------------------------------------


def test_ema_is_seeded_with_the_simple_average():
    values = pd.Series([1.0, 2, 3, 4, 5])
    out = ema(values, 3)
    assert np.isnan(out.iloc[1]) and out.iloc[2] == 2.0
    assert out.iloc[3] == pytest.approx(4 * 0.5 + 2 * 0.5)


def test_atr_of_a_steady_series_is_its_range():
    close = pd.Series(np.linspace(100, 130, 60))
    assert atr(close + 1, close - 1, close, 14).iloc[-1] == pytest.approx(2.0, abs=0.01)


def test_adx_is_high_in_a_steady_trend_and_low_when_flat():
    rising = pd.Series(np.linspace(100, 160, 120))
    zigzag = pd.Series(100 + np.tile([0.0, 2.0], 60))
    assert adx(rising + 1, rising - 1, rising, 14).iloc[-1] > 50
    assert adx(zigzag + 1, zigzag - 1, zigzag, 14).iloc[-1] < 20


def test_a_swing_needs_three_lower_candles_each_side():
    highs = np.array([1, 2, 3, 9, 3, 2, 1, 5, 4, 3, 2, 6.0])
    assert swing_points(highs, 3, highs=True).tolist() == [3, 7]
    assert swing_points(np.array([1, 2, 9, 3, 2, 1, 0.0]), 3, highs=True).tolist() == []  # only 2 candles before


def test_squeeze_marks_the_narrowest_days():
    assert squeeze(pd.Series([5.0] * 119 + [1.0]), 120, 20).iloc[-1]
    assert not squeeze(pd.Series([1.0] * 100 + [5.0] * 20), 120, 20).iloc[-1]


def test_weekly_trend_uses_only_completed_weeks():
    dates = pd.Series(pd.bdate_range("2025-01-06", periods=200))
    close = pd.Series(np.linspace(100, 300, 200))
    ok = weekly_uptrend(dates, close, 30)
    assert not ok.iloc[100]  # too few weeks yet
    assert ok.iloc[-1]


# --- situation ----------------------------------------------------------------


def test_close_below_the_200_day_average_is_a_downtrend(settings):
    closes = path(100, 150, 90, steps=150)
    ctx = Context(candles_from_closes(closes), settings)
    assert classify(ctx, len(closes) - 1)[0] == DOWNTREND


def test_a_steady_zigzag_rise_is_an_uptrend(settings):
    closes = []
    price = 100.0
    for _ in range(40):  # 8 days up 2%, 4 days down 1%: higher highs and higher lows
        for _ in range(8):
            price *= 1.02
            closes.append(price)
        for _ in range(4):
            price *= 0.99
            closes.append(price)
    for _ in range(3):
        price *= 1.02
        closes.append(price)
    ctx = Context(candles_from_closes(closes), settings)
    situation, why = classify(ctx, len(closes) - 1)
    assert situation == UPTREND, why


# --- candles ------------------------------------------------------------------


def test_bullish_and_bearish_engulfing(settings):
    ctx = ctx_of([(101, 101.5, 99.5, 100), (99.8, 102.5, 99.6, 102)], settings)
    assert _bullish_engulfing(ctx, 1)
    ctx = ctx_of([(100, 102.5, 99.6, 102), (102.2, 102.4, 99.5, 99.8)], settings)
    assert _bearish_engulfing(ctx, 1)


def test_shooting_star(settings):
    ctx = ctx_of([(100, 104, 99.8, 100.5)], settings)
    assert _shooting_star(ctx, 0)


def test_a_doji_or_inside_bar_is_not_a_trigger(settings):
    doji = ctx_of([(100, 101, 99, 100.05)], settings)
    inside = ctx_of([(100, 105, 95, 102), (101, 104, 97, 103.5)], settings)
    assert not _trigger_check(doji, 0, BREAKOUT)[1]
    assert not _trigger_check(inside, 1, BREAKOUT)[1]
    plain = ctx_of([(100, 103, 99.5, 102.8)], settings)
    assert _trigger_check(plain, 0, BREAKOUT)[1]


# --- levels -----------------------------------------------------------------


def test_stop_is_level_less_half_atr_and_kept_off_round_numbers(settings):
    ctx = ctx_of([(510, 512, 505, 511)], settings, atr=np.array([4.0]))
    level = Level("resistance", 504.20, ())
    stop, detail = _stop(ctx, 0, Candidate(BREAKOUT, level), 0.05)
    assert stop == 499.95  # 504.20 − 2.00 = 502.20; 500 lies within 0.5% below, so one tick under it
    assert "round number" in detail
    far = Level("resistance", 510.00, ())
    assert _stop(ctx, 0, Candidate(BREAKOUT, far), 0.05)[0] == 508.00  # 500 is more than 0.5% below


def test_pullback_stop_uses_the_lower_of_level_and_candle_low(settings):
    ctx = ctx_of([(512, 516, 507, 515)], settings, atr=np.array([2.0]))
    stop, _ = _stop(ctx, 0, Candidate(PULLBACK, Level("support", 509.0, ())), 0.05)
    assert stop == 506.00  # low 507 − 1.00


def room_ctx(settings, resistances):
    candles = pd.DataFrame({"date": pd.bdate_range("2026-01-05", periods=1)})
    ctx = SimpleNamespace(settings=settings, candles=candles, close=np.array([0.0]))
    return ctx, resistances


def test_room_needs_2r_from_the_highest_buy_price(settings, monkeypatch):
    import tradeguide.situation as sit

    monkeypatch.setattr(sit, "_double_tops", lambda ctx, t: [])
    ctx, _ = room_ctx(settings, None)
    for prices, expected in (([130.0], True), ([125.0], False), ([100.2], False), ([], True)):
        monkeypatch.setattr(sit, "resistance_levels", lambda c, t, lv, p=prices: [Level("resistance", x, ()) for x in p])
        ok = _room_check(ctx, 0, trigger=100.0, max_buy=100.4, stop=88.0, stop_detail="")[1]
        assert ok is expected, prices  # R = 12.40, so 2R needs resistance at 125.20 or above


def test_quantity_comes_from_the_final_stop(settings):
    from tradeguide.risk import size_position

    assert size_position(522.0, 512.0, settings.risk).quantity == 9  # ₹5,000 cap in the test settings
    big = settings.risk.__class__(**{**settings.risk.__dict__, "money_per_trade": 50_000})
    assert size_position(522.0, 512.0, big).quantity == 50


# --- events -----------------------------------------------------------------


def test_results_due_within_10_trading_days_block(settings):
    ctx = ctx_of([(1, 1, 1, 1)] * 20, settings)
    dates = (date(2026, 1, 12), date(2026, 4, 10))
    assert not _event_check("Results not due", dates, True, ctx, 0, 10, "results announcement")[1]  # 5 days ahead
    assert not _event_check("Results not due", dates, True, ctx, 5, 10, "results announcement")[1]  # on the day
    assert _event_check("Results not due", dates, True, ctx, 6, 10, "results announcement")[1]  # just after


def test_results_are_not_tested_in_the_backtest_without_a_file(settings):
    from tradeguide.situation import _results_check

    ctx = ctx_of([(1, 1, 1, 1)] * 3, settings)
    name, ok, detail = _results_check(Events(None, ()), "TCS", ctx, 0, 10, live=False)
    assert ok and "Not tested" in detail


def test_live_buy_is_blocked_without_a_confirmed_upcoming_results_date(settings):
    from tradeguide.situation import _results_check

    ctx = ctx_of([(1, 1, 1, 1)] * 3, settings)
    assert not _results_check(Events(None, ()), "TCS", ctx, 0, 10, live=True)[1]
    past_only = Events({"TCS": (date(2025, 10, 9),)}, ())
    name, ok, detail = _results_check(past_only, "TCS", ctx, 0, 10, live=True)
    assert not ok and "config/events/results.csv" in detail
    upcoming = Events({"TCS": (date(2025, 10, 9), date(2026, 3, 12))}, ())
    assert _results_check(upcoming, "TCS", ctx, 0, 10, live=True)[1]


def test_rbi_file_keeps_unscheduled_decisions_apart(tmp_path):
    from tradeguide.situation import load_events

    (tmp_path / "rbi.csv").write_text(
        "date,scheduled,label,source\n2020-02-06,yes,Sixth,u1\n2020-03-27,no,Seventh,u2\n2020-08-06,yes,Bi-monthly,u3\n"
    )
    events = load_events(tmp_path)
    assert events.rbi == (date(2020, 2, 6), date(2020, 8, 6))
    assert events.rbi_unscheduled == (date(2020, 3, 27),)
    assert events.results is None and not events.complete


def test_project_rbi_file_has_a_source_for_every_date():
    import csv

    from tradeguide.settings import PROJECT_ROOT

    with open(PROJECT_ROOT / "config" / "events" / "rbi.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows and all(r["source"].startswith("https://") and "rbi.org.in" in r["source"] for r in rows)
    assert {r["scheduled"] for r in rows} == {"yes", "no", "superseded"}


def test_a_moved_meeting_blocks_only_signals_made_before_the_move():
    from tradeguide.situation import load_events

    events = load_events()
    assert date(2020, 4, 3) in events.rbi_as_known_on(date(2020, 3, 26))
    assert date(2020, 4, 3) not in events.rbi_as_known_on(date(2020, 3, 27))
    assert date(2020, 6, 5) in events.rbi_as_known_on(date(2020, 5, 21))
    assert date(2020, 6, 5) not in events.rbi_as_known_on(date(2020, 5, 22))
    assert date(2020, 3, 27) not in events.rbi_as_known_on(date(2020, 3, 20))  # unscheduled: never a block


def test_no_events_file_passes_but_is_provisional(settings):
    ctx = ctx_of([(1, 1, 1, 1)] * 3, settings)
    name, ok, detail = _event_check("Results not due", None, False, ctx, 0, 10, "results announcement")
    assert ok and "provisional" in detail


def test_a_share_missing_from_the_results_file_fails(settings):
    ctx = ctx_of([(1, 1, 1, 1)] * 3, settings)
    assert not _event_check("Results not due", None, True, ctx, 0, 10, "results announcement")[1]
    assert not Events(None, None).complete


# --- extra exit ---------------------------------------------------------------


def test_last_higher_swing_low():
    lows = np.array([10, 9, 8, 5, 8, 9, 10, 12, 11, 10, 7, 10, 11, 12, 13.0])
    swings = swing_points(lows, 3, highs=False)
    assert swings.tolist() == [3, 10]
    assert last_higher_swing_low(lows, swings, 12, 3) is None  # the swing at 10 is confirmed only on day 13
    assert last_higher_swing_low(lows, swings, 13, 3) == 7.0  # 7 is higher than the 5 before it


def test_extra_exit_sells_at_the_next_open_after_a_close_below_the_swing_low(settings):
    rows = [(100, 101, 99, 100), (100, 101, 90, 100)]  # day 1: swing low 90
    rows += [(100, 101, 99, 100)] * 3
    rows += [(100, 101, 96, 97)]  # day 5: swing low 96, higher than 90
    rows += [(98, 101, 97.5, 100)] * 3
    rows += [(100, 104, 99.5, 103)]  # day 9: bought at 103
    rows += [(103, 103.5, 99, 99.5)] * 3  # closes stay above 96
    rows += [(99, 99.2, 95, 95.5)]  # day 13: closes below 96
    rows += [(95.2, 96, 94.8, 95.8)] * 3
    candles = pd.DataFrame(
        [dict(date=d, open=o, high=h, low=lo, close=c, volume=1)
         for d, (o, h, lo, c) in zip(pd.bdate_range("2026-01-05", periods=len(rows)), rows)]
    )
    signal = make_signal(trigger=103.0, max_buy=103.4, stop=90.0)
    trade = follow_exit(signal, candles, 9, 103.0, settings, swing_lows=np.array([1, 5])).trade
    assert trade.exit_reason == ExitReason.SWING
    assert trade.exit_date == candles["date"].iloc[14]
    without = follow_exit(signal, candles, 9, 103.0, settings, swing_lows=np.array([5]))
    assert without.trade is None or without.trade.exit_reason != ExitReason.SWING
