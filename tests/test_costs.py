import pytest

from tradeguide.backtest.costs import brokerage, buy_fill, round_trip_charges, sell_fill


def test_brokerage_is_the_lower_of_0_1pct_or_20(settings):
    assert brokerage(50_000, settings.costs) == 20
    assert brokerage(10_000, settings.costs) == 10


def test_brokerage_is_at_least_5(settings):
    assert brokerage(2_000, settings.costs) == 5


def test_round_trip_charges_worked_by_hand(settings):
    """Buy ₹50,000, sell ₹51,000, at Angel One's delivery rates."""
    c = round_trip_charges(50_000, 51_000, settings.costs)
    assert c.brokerage == 40.00  # ₹20 a side
    assert c.stt == 101.00  # 0.1% of ₹1,01,000
    assert c.exchange == 3.10  # 0.0030699% of ₹1,01,000
    assert c.sebi == 0.10  # ₹10 a crore
    assert c.stamp_duty == 7.50  # 0.015% of the buy only
    assert c.dp == 20.00
    assert c.gst == 11.38  # 18% of brokerage + exchange + SEBI + IPFT + DP
    assert c.total == pytest.approx(183.08)


def test_slippage_makes_both_fills_worse_and_keeps_the_tick(settings):
    assert buy_fill(100.05, settings.costs, 0.05) == 100.20  # 100.15005 rounded up to the next tick
    assert sell_fill(104.45, settings.costs, 0.05) == 104.30  # 104.34555 rounded down
