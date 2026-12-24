from dataclasses import replace
from datetime import date

import pandas as pd
import pytest
from builders import breakout_candles, make_signal

from tradeguide.backtest.costs import round_trip_charges
from tradeguide.backtest.report import render
from tradeguide.backtest.run import run_backtest
from tradeguide.backtest.simulate import ExitReason, simulate_signal
from tradeguide.candles import load_csv, validate
from tradeguide.data.history import Series
from tradeguide.patterns import detect_breakout
from tradeguide.revision import effective, with_revisions
from tradeguide.risk import round_to_tick
from tradeguide.settings import PROJECT_ROOT

SAMPLE = sorted((PROJECT_ROOT / "sample_data").glob("*.csv"))


def charges_check(signal):
    return next((c for c in signal.checks if c.name == "Charges vs risk"), None)


def test_charges_check_is_absent_while_switched_off(settings):
    signal = detect_breakout(breakout_candles(), 43, settings, "TEST", 0.05)
    assert charges_check(signal) is None and signal.ok


def test_charges_check_weighs_estimated_charges_against_the_planned_loss(settings):
    on = with_revisions(settings, charges_filter=True, longer_target=False)
    signal = detect_breakout(breakout_candles(), 43, on, "TEST", 0.05)
    check = charges_check(signal)
    q = signal.quantity
    expected = round_trip_charges(q * signal.max_buy, q * signal.stop, settings.costs).total
    assert f"₹{expected:,.2f}" in check.detail
    share = expected / signal.planned_loss * 100
    assert check.passed is (share <= 10)
    lenient = replace(on, revision=replace(on.revision, max_charges_to_risk_pct=100.0))
    assert charges_check(detect_breakout(breakout_candles(), 43, lenient, "TEST", 0.05)).passed


def test_a_signal_failing_the_charges_check_is_not_acted_on(settings):
    strict = with_revisions(settings, charges_filter=True, longer_target=False)
    strict = replace(strict, revision=replace(strict.revision, max_charges_to_risk_pct=0.01))
    signal = detect_breakout(breakout_candles(), 43, strict, "TEST", 0.05)
    assert not signal.ok and signal.failed_checks == ["Charges vs risk"]


def test_longer_target_uses_3r_and_a_20_day_limit(settings):
    on = effective(with_revisions(settings, charges_filter=False, longer_target=True))
    assert (on.exit.target_risk_multiple, on.exit.max_holding_days) == (3.0, 20)
    assert effective(settings) is settings


def days(*rows):
    dates = pd.bdate_range("2026-02-02", periods=len(rows))
    return validate(pd.DataFrame([dict(date=d, open=o, high=h, low=l, close=c, volume=1) for d, (o, h, l, c) in zip(dates, rows)]))


def test_a_3r_target_holds_past_the_old_2r_target_and_the_old_10_day_limit(settings):
    flat = (99.0, 99.5, 98.6, 99.2)
    held = (100.0, 105.0, 99.6, 103.0)  # reaches the old 2R target (104.60) but not 3R (106.80)
    rows = [flat, (99.5, 100.2, 99.4, 100.0)] + [held] * 14 + [(103.0, 107.0, 102.5, 106.5)]
    on = effective(with_revisions(settings, charges_filter=False, longer_target=True))
    trade = simulate_signal(make_signal(), days(*rows), 0, on).trade
    assert trade.target == 106.80  # 100.20 + 3 × (100.20 − 98)
    assert trade.exit_reason == ExitReason.TARGET
    assert trade.exit_date == days(*rows)["date"].iloc[16]  # day 15 after the buy, past the old 10-day limit
    old = simulate_signal(make_signal(), days(*rows), 0, settings).trade
    assert old.target == 104.60 and old.exit_reason == ExitReason.TARGET


def sample_series():
    return {p.stem: Series(p.stem, load_csv(p), 0.05, ()) for p in SAMPLE}


def test_the_backtest_applies_the_longer_target_to_every_trade(settings):
    on = with_revisions(settings, charges_filter=False, longer_target=True)
    result = run_backtest(sample_series(), on, date(2025, 3, 1), None, None, "B")
    trades = [t for r in result.rules.values() for t in r.portfolio.taken]
    assert trades
    for t in trades:
        assert t.target == round_to_tick(t.entry_price + 3 * (t.entry_price - t.stop), 0.05, "up")


def test_with_both_switches_off_nothing_changes(settings):
    off = with_revisions(settings, charges_filter=False, longer_target=False)
    a = run_backtest(sample_series(), settings, date(2025, 3, 1), None, None, "Sample data")
    b = run_backtest(sample_series(), off, date(2025, 3, 1), None, None, "Sample data")
    assert render(a, settings, sample=True) == render(b, off, sample=True)
