import re

import pytest
from builders import breakout_candles, hammer_candles, make_signal

from tradeguide.candles import load_csv
from tradeguide.engine import EntryStatus, entry_for_day, entry_for_price, scan_day, scan_history
from tradeguide.levels import resistance_levels, support_levels
from tradeguide.patterns import breakout_indicators, detect_breakout, detect_hammer
from tradeguide.settings import PROJECT_ROOT

SAMPLE = PROJECT_ROOT / "sample_data" / "DEMOA.csv"


def test_scan_day_finds_the_breakout_on_the_last_candle(settings):
    [signal] = scan_day(breakout_candles(), settings, "TEST")
    assert signal.pattern == "breakout" and signal.ok


def test_scan_day_finds_the_hammer_on_the_last_candle(settings):
    [signal] = scan_day(hammer_candles(), settings, "TEST")
    assert signal.pattern == "hammer" and signal.ok


def test_disabled_patterns_are_not_scanned(settings):
    from dataclasses import replace

    off = replace(settings, breakout=replace(settings.breakout, enabled=False))
    assert scan_day(breakout_candles(), off, "TEST") == []


def test_scan_history_signals_only_on_the_breakout_day(settings):
    candles = breakout_candles()
    signals = [s for s in scan_history(candles, settings, "TEST") if s.ok]
    assert [s.signal_date for s in signals] == [candles.date.iloc[-1]]


def test_rules_ignore_every_candle_after_day_t(settings):
    """No look-ahead: replacing all later candles with nonsense changes nothing on day t."""
    candles = load_csv(SAMPLE)
    full_indicators = breakout_indicators(candles, settings.breakout)
    found = 0
    for t in range(settings.levels.lookback_days, len(candles) - 1):
        poisoned = candles.copy()
        poisoned.loc[t + 1 :, ["open", "high", "low", "close"]] = 1.0
        poisoned.loc[t + 1 :, "volume"] = 0.0
        assert resistance_levels(candles, t, settings.levels) == resistance_levels(poisoned, t, settings.levels)
        assert support_levels(candles, t, settings.levels) == support_levels(poisoned, t, settings.levels)
        assert breakout_indicators(poisoned, settings.breakout).iloc[t].equals(full_indicators.iloc[t])
        for detect in (detect_breakout, detect_hammer):
            result = detect(candles, t, settings, "DEMOA", 0.05)
            assert result == detect(poisoned, t, settings, "DEMOA", 0.05)
            found += result is not None
    assert found > 10  # the comparison covered real detections, not only empty days


def test_scan_history_matches_scanning_with_only_past_data(settings):
    candles = load_csv(SAMPLE)
    full = scan_history(candles, settings, "DEMOA")
    cutoff = 300
    cutoff_date = candles.date[cutoff]
    assert [s for s in full if s.signal_date <= cutoff_date] == scan_history(candles.iloc[: cutoff + 1], settings, "DEMOA")


# Entry: trigger 100.00, highest buy 100.40, stop 98.00, target 2× the risk.


def test_opening_above_the_trigger_within_0_4pct_buys_at_the_open(settings):
    decision = entry_for_day(make_signal(), 1, open_=100.20, high=101.0, low=99.9, settings=settings)
    assert decision.status == EntryStatus.BUY
    assert decision.price == 100.20
    assert decision.target == 104.60  # 100.20 + 2 × 2.20


def test_opening_at_exactly_the_highest_buy_price_buys(settings):
    decision = entry_for_day(make_signal(), 1, open_=100.40, high=101.0, low=100.0, settings=settings)
    assert decision.status == EntryStatus.BUY and decision.price == 100.40


def test_opening_more_than_0_4pct_above_skips_that_day_only(settings):
    signal = make_signal()
    day1 = entry_for_day(signal, 1, open_=100.45, high=101.0, low=100.0, settings=settings)
    assert day1.status == EntryStatus.SKIP_DAY
    assert "Don't chase it" in day1.reason
    day2 = entry_for_day(signal, 2, open_=99.80, high=100.50, low=99.5, settings=settings)
    assert day2.status == EntryStatus.BUY
    assert day2.price == 100.05  # first price above the trigger


def test_crossing_the_trigger_during_the_day_buys_one_tick_above(settings):
    decision = entry_for_day(make_signal(), 1, open_=99.50, high=100.80, low=99.20, settings=settings)
    assert decision.status == EntryStatus.BUY
    assert decision.price == 100.05
    assert decision.target == 104.15  # 100.05 + 2 × 2.05


def test_touching_but_not_passing_the_trigger_waits(settings):
    decision = entry_for_day(make_signal(), 1, open_=99.50, high=100.00, low=99.20, settings=settings)
    assert decision.status == EntryStatus.WAIT


def test_trigger_expires_after_3_trading_days(settings):
    signal = make_signal()
    assert entry_for_day(signal, 3, 99.5, 99.9, 99.0, settings).status == EntryStatus.WAIT
    assert entry_for_day(signal, 4, 100.2, 101.0, 100.0, settings).status == EntryStatus.EXPIRED


def test_hammer_cancels_when_it_opens_at_the_stop(settings):
    decision = entry_for_day(make_signal(cancel_if_stop_hit_first=True), 1, 97.90, 100.80, 97.50, settings)
    assert decision.status == EntryStatus.CANCELLED


def test_hammer_cancels_when_it_falls_to_the_stop_without_the_trigger(settings):
    decision = entry_for_day(make_signal(cancel_if_stop_hit_first=True), 1, 99.0, 99.90, 97.50, settings)
    assert decision.status == EntryStatus.CANCELLED


def test_hammer_day_reaching_both_assumes_the_worse_case_and_buys(settings):
    decision = entry_for_day(make_signal(cancel_if_stop_hit_first=True), 1, 99.0, 100.80, 97.50, settings)
    assert decision.status == EntryStatus.BUY  # the backtest then stops it out the same day


def test_breakout_does_not_cancel_on_the_stop(settings):
    decision = entry_for_day(make_signal(cancel_if_stop_hit_first=False), 1, 99.0, 99.90, 97.50, settings)
    assert decision.status == EntryStatus.WAIT


@pytest.mark.parametrize(
    "price, cancel, status",
    [
        (99.95, False, EntryStatus.WAIT),
        (100.00, False, EntryStatus.WAIT),
        (100.30, False, EntryStatus.BUY),
        (100.40, False, EntryStatus.BUY),
        (100.45, False, EntryStatus.SKIP_DAY),
        (97.90, False, EntryStatus.WAIT),
        (97.90, True, EntryStatus.CANCELLED),
    ],
)
def test_live_price_uses_the_same_rules(settings, price, cancel, status):
    assert entry_for_price(make_signal(cancel_if_stop_hit_first=cancel), 1, price, settings).status == status


def test_live_buy_target_comes_from_the_price(settings):
    decision = entry_for_price(make_signal(), 2, 100.30, settings)
    assert decision.target == 104.90  # 100.30 + 2 × 2.30


def test_live_price_after_3_days_has_expired(settings):
    assert entry_for_price(make_signal(), 4, 100.30, settings).status == EntryStatus.EXPIRED


def test_no_code_places_changes_or_cancels_orders():
    """Spec rule 4. Fails if any SmartAPI order or GTT call appears in the app's code."""
    banned = re.compile(r"(place|modify|cancel)_?order|gtt_?(create|modify|cancel)", re.IGNORECASE)
    for source in (PROJECT_ROOT / "src").rglob("*.py"):
        assert not banned.search(source.read_text()), source
