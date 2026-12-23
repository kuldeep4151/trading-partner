from dataclasses import replace

import pytest

from tradeguide.risk import (
    check_new_trade,
    highest_buy_price,
    is_paused,
    open_risk,
    round_to_tick,
    shares_for_risk,
    size_position,
    target_price,
)


@pytest.fixture
def no_money_cap(settings):
    return replace(settings.risk, money_per_trade=10_000_000)


def test_spec_example_entry_520_stop_512_gives_62_shares():
    assert shares_for_risk(500, 520, 512) == 62


def test_spec_example_through_position_sizing(no_money_cap):
    sizing = size_position(520, 512, no_money_cap)
    assert sizing.quantity == 62
    assert sizing.planned_loss == 496.0


def test_sizing_uses_the_highest_allowed_buy_price(no_money_cap):
    # Trigger 520 allows up to 520 + 0.4% = 522.08, rounded down to 522.05.
    max_buy = highest_buy_price(520, 0.4, 0.05)
    assert max_buy == 522.05
    sizing = size_position(max_buy, 512, no_money_cap)
    assert sizing.quantity == 49  # 500 / 10.05 = 49.75
    assert sizing.planned_loss == 492.45


def test_loss_at_the_stop_never_exceeds_500_whatever_the_fill(no_money_cap):
    for trigger in (101.3, 249.95, 520.0, 1499.5, 3210.1):
        for stop_pct in (0.5, 1.5, 3.0, 7.0):
            stop = round_to_tick(trigger * (1 - stop_pct / 100), 0.05, "down")
            max_buy = highest_buy_price(trigger, 0.4, 0.05)
            sizing = size_position(max_buy, stop, no_money_cap)
            assert sizing.planned_loss <= 500
            assert (sizing.quantity + 1) * (max_buy - stop) > 500 - 1e-9  # one more share would break it


def test_exact_division_is_not_spoiled_by_float_noise():
    assert shares_for_risk(500, 522.05, 512.05) == 50


def test_no_shares_when_the_stop_is_not_below_the_price():
    assert shares_for_risk(500, 100, 100) == 0
    assert shares_for_risk(500, 100, 101) == 0


def test_no_shares_when_one_share_risks_more_than_500(no_money_cap):
    sizing = size_position(1600, 1000, no_money_cap)
    assert sizing.quantity == 0
    assert sizing.planned_loss == 0.0


def test_money_per_trade_reduces_quantity(settings):
    sizing = size_position(520, 512, settings.risk)  # ₹5,000 allows 9 shares at 520
    assert sizing.quantity == 9
    assert sizing.by_risk == 62
    assert sizing.capped_by_money
    assert sizing.planned_loss == 72.0


def test_money_per_trade_never_increases_quantity(no_money_cap):
    sizing = size_position(520, 512, no_money_cap)
    assert sizing.quantity == sizing.by_risk == 62
    assert not sizing.capped_by_money


@pytest.mark.parametrize(
    "price, tick, direction, expected",
    [
        (522.08, 0.05, "down", 522.05),
        (90.2097, 0.05, "down", 90.20),
        (104.61, 0.05, "up", 104.65),
        (104.65, 0.05, "up", 104.65),
        (101.32, 0.05, "nearest", 101.30),
        (101.33, 0.05, "nearest", 101.35),
        (500 * 1.004, 0.05, "down", 502.00),  # float gives 502.00000000000006 or 501.999...
        (250.123, 0.01, "down", 250.12),
        (1234.56, 0.10, "up", 1234.60),
    ],
)
def test_round_to_tick(price, tick, direction, expected):
    assert round_to_tick(price, tick, direction) == expected


def test_target_is_twice_the_risk_from_the_fill():
    assert target_price(100.20, 98.00, 2.0, 0.05) == 104.60


def test_target_rounds_up_so_reward_is_at_least_twice_the_risk():
    # 100.23 + 2 × 2.23 = 104.69, up to 104.70.
    assert target_price(100.23, 98.00, 2.0, 0.05) == 104.70


def test_open_risk():
    assert open_risk(62, 520, 512) == 496.0
    assert open_risk(10, 100, 101) == 0.0


def test_daily_limit_allows_exactly_1000(settings):
    check = check_new_trade(300, losses_today=300, open_risks=[250, 150], cumulative_loss=300, risk=settings.risk)
    assert check.allowed
    assert "₹1,000.00 of the ₹1,000.00" in check.reason


def test_daily_limit_blocks_rather_than_shrinks(settings):
    check = check_new_trade(300.01, losses_today=300, open_risks=[250, 150], cumulative_loss=300, risk=settings.risk)
    assert not check.allowed
    assert "Over the daily limit" in check.reason
    assert "₹700.00" in check.reason


def test_total_stop_pauses_everything_at_2000(settings):
    assert not is_paused(1999.99, settings.risk)
    assert is_paused(2000, settings.risk)
    check = check_new_trade(10, losses_today=0, open_risks=[], cumulative_loss=2000, risk=settings.risk)
    assert not check.allowed
    assert check.reason.startswith("Paused")
