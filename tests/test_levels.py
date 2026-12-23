import numpy as np
from builders import breakout_candles, candles_from_closes, hammer_candles, path

from tradeguide.levels import resistance_levels, support_levels


def test_two_touches_within_1pct_make_resistance_at_the_highest(settings):
    candles = breakout_candles()
    [level] = resistance_levels(candles, 43, settings.levels)
    assert level.kind == "resistance"
    assert level.price == 100.0
    assert level.touches == 2
    assert level.touch_dates == (candles.date[18], candles.date[30])


def test_touches_more_than_1pct_apart_make_no_level(settings):
    # Highs 100.00 and 98.50 are 1.5% apart.
    closes = path(92, 96, 90, 99.5, 93, 98.0, 94, 97, steps=6)
    candles = candles_from_closes(closes + [101.0])
    assert resistance_levels(candles, 43, settings.levels) == []


def test_a_swing_counts_only_after_the_next_candle_closes(settings):
    # Swing highs on day 24 (100.00) and day 41 (99.70). Day 41 is only a
    # confirmed swing once day 42 has closed, so it counts from day 43 on.
    closes = path(92, 96, 90, 99.5, 93, 97, steps=8) + [99.2, 98.0, 97.5]
    candles = candles_from_closes(closes)
    assert resistance_levels(candles, 42, settings.levels) == []
    [level] = resistance_levels(candles, 43, settings.levels)
    assert level.price == 100.0
    assert level.touch_dates == (candles.date[24], candles.date[41])


def test_a_close_above_since_the_first_touch_rejects_the_level(settings):
    # Touch at 100.00, a close at 103 above it, then a touch at 99.70.
    closes = path(92, 96, 90, 99.5, 95, 103, 93, 99.2, 94, 97, steps=5)
    candles = candles_from_closes(closes + [101.0])
    assert resistance_levels(candles, 46, settings.levels) == []


def test_a_close_above_before_the_first_touch_does_not_reject_the_level(settings):
    # Closes up to 120 early in the window, then touches at 100.00 and 99.70.
    closes = list(np.linspace(110, 119, 32)) + [120, 97, 98, 99.5, 98, 98.5, 99.2, 98.6, 98.8, 100.6]
    candles = candles_from_closes(closes)
    [level] = resistance_levels(candles, 41, settings.levels)
    assert level.price == 100.0
    assert level.touches == 2


def test_touches_inside_a_wider_zone_make_one_level_at_its_highest_touch(settings):
    # Touches at 100.00, 99.70 and later 100.50: one zone, one level at 100.50.
    closes = path(92, 96, 90, 99.5, 93, 99.2, 94, 100.0, 95, 97, steps=5)
    candles = candles_from_closes(closes + [100.3])
    [level] = resistance_levels(candles, 46, settings.levels)
    assert level.price == 100.5
    assert level.touches == 3


def test_support_sits_at_the_lowest_touch(settings):
    candles = hammer_candles()
    [level] = support_levels(candles, 43, settings.levels)
    assert level.kind == "support"
    assert level.price == 90.0
    assert level.touch_dates == (candles.date[18], candles.date[30])


def test_no_levels_without_a_full_window(settings):
    candles = breakout_candles()
    assert resistance_levels(candles, 39, settings.levels) == []
