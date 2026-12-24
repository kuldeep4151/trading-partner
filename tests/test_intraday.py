from datetime import datetime, timedelta

import pandas as pd
import pytest
from builders import make_signal

from tradeguide.backtest.intraday import align_to_daily, cpr_top, hourly, intraday_entry, swing_low_unbroken


def bars(day, rows):
    """15-minute candles from 09:15 on `day`, from (open, high, low, close, volume) rows."""
    start = datetime.fromisoformat(f"{day} 09:15")
    return pd.DataFrame(
        [dict(time=start + timedelta(minutes=15 * k), open=o, high=h, low=l, close=c, volume=v) for k, (o, h, l, c, v) in enumerate(rows)]
    )


def daily(rows):
    return pd.DataFrame(
        [dict(date=d, open=o, high=h, low=l, close=c, volume=1) for d, (o, h, l, c) in zip(pd.bdate_range("2026-02-02", periods=len(rows)), rows)]
    )


def test_unadjusted_15_minute_candles_are_scaled_to_the_daily_basis():
    """TATASTEEL on 2017-06-30: daily O 50.33 H 51.60 L 49.92, 15-minute candles at 10x."""
    b = bars("2017-06-30", [(503.3, 515.0, 499.2, 510.0, 1000), (510.0, 516.0, 505.0, 513.9, 1000)])
    scaled = align_to_daily(b, 50.33, 51.60, 49.92)
    assert scaled["high"].max() == pytest.approx(51.60, rel=1e-3)
    assert scaled["volume"].iloc[0] == pytest.approx(10_000, rel=1e-3)


def test_candles_that_disagree_with_the_daily_candle_count_as_missing():
    b = bars("2017-06-30", [(100.0, 110.0, 90.0, 105.0, 1000)])
    assert align_to_daily(b, 100.0, 104.0, 95.0) is None


def test_cpr_top():
    # pivot = 100, BC = 100.5, TC = 99.5 → top 100.5
    assert cpr_top(102, 99, 99) == pytest.approx(100.5)


def test_hourly_candles_end_at_each_hour_and_the_close():
    b = bars("2026-02-03", [(1, 1, 1 - k * 0.01, 1, 1) for k in range(25)])
    h = hourly(b)
    assert len(h) == 7
    assert h["end"].iloc[0] == pd.Timestamp("2026-02-03 10:15")
    assert h["end"].iloc[-1] == pd.Timestamp("2026-02-03 15:30")


def test_swing_low_unbroken():
    lows = pd.DataFrame({"end": range(9), "low": [5, 4, 3, 1, 3, 4, 5, 4.5, 4.2]})
    assert swing_low_unbroken(lows, 3)[0]
    broken = pd.DataFrame({"end": range(9), "low": [5, 4, 3, 1, 3, 4, 5, 0.5, 4.2]})
    assert not swing_low_unbroken(broken, 3)[0]


def history_day(day):
    """A quiet day whose 1-hour lows dip to 96.50 at 12:15–13:15: a swing low, confirmed by the close."""
    hour_lows = [99.0, 98.5, 98.0, 96.5, 97.5, 98.0, 98.5]
    lows = [low for low in hour_lows[:-1] for _ in range(4)] + [hour_lows[-1]]
    return bars(day, [(l + 0.5, l + 1.0, l, l + 0.6, 1000) for l in lows])


def test_buys_at_the_next_open_after_a_close_above_the_trigger(settings):
    candles = daily([(99, 100, 98, 99.5), (99, 99.8, 97, 99.4), (99.5, 101, 99.3, 100.8)])
    signal = make_signal(trigger=100.0, max_buy=100.4, stop=95.0)
    day2 = bars("2026-02-04", [(99.5, 99.9, 99.4, 99.8, 1000), (99.8, 100.3, 99.7, 100.2, 1000), (100.25, 100.6, 100.1, 100.5, 1000)])
    by_day = {pd.Timestamp("2026-02-03").date(): history_day("2026-02-03"), pd.Timestamp("2026-02-04").date(): day2}
    entry = intraday_entry(signal, candles, 0, by_day, settings)
    assert entry.status == "buy"
    assert entry.price == 100.25
    assert entry.day == 2


def test_too_far_above_the_trigger_waits_for_a_later_candle(settings):
    candles = daily([(99, 100, 98, 99.5), (99, 99.8, 97, 99.4), (99.5, 101.5, 99.3, 100.8)])
    signal = make_signal(trigger=100.0, max_buy=100.4, stop=95.0)
    day2 = bars("2026-02-04", [
        (99.5, 100.9, 99.0, 100.8, 1000),   # closes above the trigger ...
        (100.9, 101.0, 99.6, 100.2, 1000),  # ... but the next open 100.90 is too high; this one closes above too
        (100.30, 100.5, 100.2, 100.4, 1000),  # bought here at 100.30, above VWAP 100.25
    ])
    by_day = {pd.Timestamp("2026-02-03").date(): history_day("2026-02-03"), pd.Timestamp("2026-02-04").date(): day2}
    entry = intraday_entry(signal, candles, 0, by_day, settings)
    assert entry.status == "buy" and entry.price == 100.30


def test_cancelled_when_the_stop_comes_first(settings):
    candles = daily([(99, 100, 98, 99.5), (99, 99.8, 94, 95)])
    signal = make_signal(trigger=100.0, max_buy=100.4, stop=95.0)
    day1 = bars("2026-02-03", [(99, 99.2, 94.9, 95.1, 1000)])
    entry = intraday_entry(signal, candles, 0, {pd.Timestamp("2026-02-03").date(): day1}, settings)
    assert entry.status == "cancelled"


def test_days_without_15_minute_data_cannot_buy(settings):
    candles = daily([(99, 100, 98, 99.5)] + [(99.5, 101, 99, 100.5)] * 3)
    signal = make_signal(trigger=100.0, max_buy=100.4, stop=95.0)
    entry = intraday_entry(signal, candles, 0, {}, settings)
    assert entry.status == "expired" and entry.missing_days == 3
