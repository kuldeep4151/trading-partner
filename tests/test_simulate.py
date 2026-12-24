"""One signal through entry and exit. Signal: trigger 100, highest buy 100.40, stop 98, 10 shares."""

import pandas as pd
from builders import make_signal

from tradeguide.backtest.simulate import ExitReason, Status, simulate_signal
from tradeguide.candles import validate

FLAT = (99.0, 99.5, 98.6, 99.2)  # never reaches the trigger or the stop


def days(*rows):
    """Candles from (open, high, low, close); row 0 is the signal day."""
    dates = pd.bdate_range("2026-02-02", periods=len(rows))
    return validate(
        pd.DataFrame(
            [dict(date=d, open=o, high=h, low=lo, close=c, volume=100_000) for d, (o, h, lo, c) in zip(dates, rows)]
        )
    )


def test_target_hit_after_crossing_the_trigger(settings):
    candles = days(FLAT, (99.5, 100.2, 99.4, 100.0), (101.0, 105.0, 100.8, 104.0))
    outcome = simulate_signal(make_signal(), candles, 0, settings)
    trade = outcome.trade
    assert outcome.status == Status.TRADED
    assert trade.entry_price == 100.20  # first price above 100 is 100.05; plus 0.1% is 100.15005, rounded up
    assert trade.target == 104.60  # 100.20 + 2 × (100.20 − 98)
    assert trade.exit_reason == ExitReason.TARGET
    assert trade.exit_price == 104.45  # 104.60 less 0.1% is 104.4954, rounded down
    assert trade.gross_pnl == 42.50
    assert trade.net_pnl == round(42.50 - trade.charges.total, 2)


def test_gap_below_the_stop_sells_at_the_open(settings):
    candles = days(FLAT, (100.2, 100.3, 99.8, 100.0), (97.0, 97.5, 96.5, 97.2))
    trade = simulate_signal(make_signal(), candles, 0, settings).trade
    assert trade.exit_reason == ExitReason.STOP_GAP
    assert trade.exit_price == 96.90  # 97.00 less 0.1%


def test_gap_above_the_target_sells_at_the_open(settings):
    candles = days(FLAT, (100.2, 100.3, 99.8, 100.0), (106.0, 107.0, 105.5, 106.5))
    trade = simulate_signal(make_signal(), candles, 0, settings).trade
    assert trade.exit_reason == ExitReason.TARGET_GAP
    assert trade.exit_price == 105.85  # 106.00 less 0.1%, rounded down


def test_a_day_touching_stop_and_target_counts_the_stop(settings):
    candles = days(FLAT, (100.2, 100.3, 99.8, 100.0), (100.0, 105.0, 97.5, 101.0))
    trade = simulate_signal(make_signal(), candles, 0, settings).trade
    assert trade.exit_reason == ExitReason.STOP
    assert trade.exit_price == 97.90  # the stop 98.00 less 0.1%


def test_stop_on_the_day_of_buying(settings):
    candles = days(FLAT, (100.2, 100.3, 97.9, 98.5))
    trade = simulate_signal(make_signal(), candles, 0, settings).trade
    assert trade.entry_date == trade.exit_date
    assert trade.exit_reason == ExitReason.STOP


def test_time_limit_sells_at_the_close_of_the_10th_day_after_buying(settings):
    held = (100.0, 100.6, 99.6, 100.3)
    candles = days(FLAT, (100.2, 100.3, 99.8, 100.0), *[held] * 9, (100.0, 100.6, 99.6, 100.5))
    trade = simulate_signal(make_signal(), candles, 0, settings).trade
    assert trade.exit_reason == ExitReason.TIME
    assert trade.exit_date == candles["date"].iloc[11]
    assert trade.exit_price == 100.35  # close 100.50 less 0.1%, rounded down


def test_expires_after_3_days_without_the_trigger(settings):
    candles = days(FLAT, FLAT, FLAT, FLAT, (100.2, 100.3, 99.8, 100.0))
    assert simulate_signal(make_signal(), candles, 0, settings).status == Status.EXPIRED


def test_hammer_is_cancelled_when_the_stop_comes_first(settings):
    candles = days(FLAT, (99.0, 99.5, 97.9, 98.2))
    signal = make_signal(cancel_if_stop_hit_first=True)
    assert simulate_signal(signal, candles, 0, settings).status == Status.CANCELLED


def test_unfinished_when_the_data_ends_first(settings):
    candles = days(FLAT, (100.2, 100.3, 99.8, 100.0), (100.0, 100.6, 99.6, 100.3))
    assert simulate_signal(make_signal(), candles, 0, settings).status == Status.UNFINISHED
