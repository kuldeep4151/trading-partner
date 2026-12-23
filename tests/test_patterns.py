from dataclasses import replace

import numpy as np
import pytest
from builders import breakout_candles, candles_from_closes, hammer_candles, path, with_candle

from tradeguide.patterns import detect_breakout, detect_hammer, hammer_shape

TICK = 0.05


def test_breakout_passes_every_rule(settings):
    signal = detect_breakout(breakout_candles(), 43, settings, "TEST", TICK)
    assert signal.ok, signal.failed_checks
    assert signal.pattern == "breakout"
    assert signal.level.price == 100.0
    assert signal.trigger == 101.30  # the breakout candle's high
    assert signal.max_buy == 101.70  # 101.30 + 0.4% = 101.7052, down to the tick
    assert signal.stop == 98.50  # 1.5% below 100.00
    assert signal.quantity == 49  # ₹5,000 / 101.70; the risk budget alone allows 156
    assert signal.planned_loss == pytest.approx(156.80)
    assert [c.name for c in signal.checks] == [
        "Resistance", "Close above resistance", "Volume", "RSI", "Trend", "Quantity",
    ]
    assert "98.50" in signal.disproved_if


def test_breakout_size_from_the_risk_budget_alone(settings):
    roomy = replace(settings, risk=replace(settings.risk, money_per_trade=1_000_000))
    signal = detect_breakout(breakout_candles(), 43, roomy, "TEST", TICK)
    assert signal.quantity == 156  # 500 / (101.70 - 98.50) = 156.25
    assert signal.planned_loss == pytest.approx(499.20)


def test_breakout_with_low_volume_fails_only_volume(settings):
    signal = detect_breakout(breakout_candles(volume=120_000), 43, settings, "TEST", TICK)
    assert signal.failed_checks == ["Volume"]
    assert "1.20×" in signal.checks[2].detail


def test_breakout_volume_at_exactly_1_5x_passes(settings):
    signal = detect_breakout(breakout_candles(volume=150_000), 43, settings, "TEST", TICK)
    assert signal.ok


def test_breakout_with_rsi_70_or_more_fails_only_rsi(settings):
    # Touches at 100.00 and 99.70, then 20 straight up days into the breakout.
    closes = list(np.linspace(85, 95, 14)) + [96, 99.5, 96, 97, 99.2, 95, 90] + list(np.linspace(90, 99, 21)[1:])
    candles = with_candle(candles_from_closes(closes + [101.0]), -1, volume=200_000)
    signal = detect_breakout(candles, 41, settings, "TEST", TICK)
    assert signal.failed_checks == ["RSI"]


def test_breakout_below_its_10_day_average_fails_only_trend(settings):
    # A close of 120 before the first touch keeps the 10-day average above the breakout close.
    closes = list(np.linspace(110, 119, 32)) + [120, 97, 98, 99.5, 98, 98.5, 99.2, 98.6, 98.8, 100.6]
    candles = with_candle(candles_from_closes(closes), -1, volume=200_000)
    signal = detect_breakout(candles, 41, settings, "TEST", TICK)
    assert signal.failed_checks == ["Trend"]


def test_breakout_fails_quantity_when_one_share_risks_too_much(settings):
    tight = replace(settings, risk=replace(settings.risk, risk_per_trade=3.0))
    signal = detect_breakout(breakout_candles(), 43, tight, "TEST", TICK)
    assert signal.failed_checks == ["Quantity"]
    assert signal.quantity == 0


def test_no_breakout_without_a_close_above_resistance(settings):
    candles = breakout_candles(high=100.4, close=99.9)
    assert detect_breakout(candles, 43, settings, "TEST", TICK) is None


def test_no_breakout_when_the_level_was_broken_since_its_first_touch(settings):
    closes = path(92, 96, 90, 99.5, 95, 103, 93, 99.2, 94, 97, steps=5)
    candles = with_candle(candles_from_closes(closes + [101.0]), -1, open=97.4, high=101.3, low=97.2, volume=250_000)
    assert detect_breakout(candles, 46, settings, "TEST", TICK) is None


def test_no_breakout_when_closing_inside_the_resistance_zone(settings):
    # The zone's highest touch is 100.50, so a close at 100.30 has not broken out.
    closes = path(92, 96, 90, 99.5, 93, 99.2, 94, 100.0, 95, 97, steps=5)
    candles = with_candle(candles_from_closes(closes + [100.3]), -1, volume=250_000)
    assert detect_breakout(candles, 46, settings, "TEST", TICK) is None


def test_hammer_at_support_passes_every_rule(settings):
    signal = detect_hammer(hammer_candles(), 43, settings, "TEST", TICK)
    assert signal.ok, signal.failed_checks
    assert signal.pattern == "hammer"
    assert signal.level.price == 90.0
    assert signal.trigger == 91.70  # the hammer's high
    assert signal.max_buy == 92.05  # 91.70 + 0.4% = 92.0668, down to the tick
    assert signal.stop == 90.20  # 0.1% below the 90.30 low = 90.2097, down to the tick
    assert signal.quantity == 54  # ₹5,000 / 92.05; the risk budget alone allows 270
    assert signal.planned_loss == pytest.approx(99.90)
    assert signal.cancel_if_stop_hit_first
    assert [c.name for c in signal.checks] == ["Support", "Hammer shape", "Near support", "Quantity"]


def test_hammer_far_from_support_fails_only_near_support(settings):
    candles = hammer_candles(open=93.4, high=93.9, low=92.5, close=93.7)
    signal = detect_hammer(candles, 43, settings, "TEST", TICK)
    assert signal.failed_checks == ["Near support"]
    assert "2.78%" in signal.checks[2].detail


def test_no_hammer_when_the_upper_wick_is_too_long(settings):
    assert detect_hammer(hammer_candles(high=92.2), 43, settings, "TEST", TICK) is None


@pytest.mark.parametrize(
    "o, h, l, c, expected",
    [
        (91.2, 91.7, 90.3, 91.5, True),  # body 0.3, lower 0.9, upper 0.2
        (91.5, 91.7, 90.3, 91.2, True),  # same shape, red body
        (91.2, 91.5, 90.6, 91.5, True),  # lower exactly 2× body, no upper wick
        (91.2, 91.8, 90.6, 91.5, True),  # upper exactly equal to body
        (91.2, 91.81, 90.6, 91.5, False),  # upper just over the body
        (91.2, 91.5, 90.65, 91.5, False),  # lower just under 2× body
        (91.0, 91.0, 90.0, 91.0, True),  # no body, no upper wick
        (91.0, 91.2, 90.0, 91.0, False),  # no body but an upper wick
        (91.0, 91.0, 91.0, 91.0, False),  # no range at all
    ],
)
def test_hammer_shape(settings, o, h, l, c, expected):
    assert hammer_shape(o, h, l, c, settings.hammer).ok is expected
