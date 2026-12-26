"""Your plan: emergency fund, SIP schedule and trading money cap (docs/decisions.md, 2026-12-26)."""

from datetime import date

import pytest

from tradeguide.invest import (
    Plan,
    PlanError,
    cap_check,
    emergency_check,
    emergency_short,
    inr,
    invested_total,
    next_sip_date,
    plan_from_form,
    sip_due,
    sip_streak,
    trading_cap,
)

FORM = {"monthly_expenses": 40000, "emergency_fund": 240000, "sip_amount": 10000, "sip_day": 5,
        "index_fund_value": 300000, "trading_money": 50000}


def plan(**changes) -> Plan:
    return plan_from_form({**FORM, **changes})


def test_form_figures_are_checked():
    assert plan().sip_day == 5 and plan(sip_day="7").sip_day == 7
    with pytest.raises(PlanError, match="Fill in every figure: SIP day"):
        plan_from_form({**FORM, "sip_day": ""})
    with pytest.raises(PlanError, match="cannot be negative"):
        plan(trading_money=-1)
    with pytest.raises(PlanError, match="above ₹0"):
        plan(monthly_expenses=0)
    for day in (0, 29, 5.5):
        with pytest.raises(PlanError, match="1 to 28"):
            plan(sip_day=day)
    with pytest.raises(PlanError, match="number"):
        plan(emergency_fund="lots")
    with pytest.raises(PlanError, match="negative"):
        plan(emergency_fund=float("nan"))


def test_emergency_fund_is_six_months_of_expenses(settings):
    assert emergency_short(plan(), settings.invest) == 0
    assert emergency_check(plan(), settings.invest)[0]
    ok, reason = emergency_check(plan(emergency_fund=200000), settings.invest)
    assert not ok and "₹40,000.00 to go" in reason and "₹2,40,000.00" in reason
    ok, reason = emergency_check(None, settings.invest)
    assert not ok and "Fill in your plan first" in reason


def test_sip_is_due_from_its_day_until_recorded():
    p = plan(sip_day=5)
    assert not sip_due(p, set(), date(2026, 12, 4))
    assert sip_due(p, set(), date(2026, 12, 5)) and sip_due(p, set(), date(2026, 12, 31))
    assert not sip_due(p, {"2026-12"}, date(2026, 12, 20))
    assert not sip_due(plan(sip_amount=0), set(), date(2026, 12, 20))  # no SIP chosen: nothing is due
    assert not sip_due(None, set(), date(2026, 12, 20))


def test_next_sip_date():
    p = plan(sip_day=5)
    assert next_sip_date(p, set(), date(2026, 12, 3)) == date(2026, 12, 5)
    assert next_sip_date(p, set(), date(2026, 12, 9)) == date(2026, 12, 9)  # due now
    assert next_sip_date(p, {"2026-12"}, date(2026, 12, 9)) == date(2027, 1, 5)


def test_streak_counts_months_in_a_row_and_waits_for_this_month():
    assert sip_streak({"2026-10", "2026-11", "2026-12"}, date(2026, 12, 20)) == 3
    assert sip_streak({"2026-10", "2026-11"}, date(2026, 12, 2)) == 2  # December not done yet: no break
    assert sip_streak({"2026-09", "2026-11"}, date(2026, 12, 2)) == 1  # October missed
    assert sip_streak({"2026-12", "2027-01"}, date(2027, 1, 10)) == 2  # across the year
    assert sip_streak(set(), date(2026, 12, 2)) == 0


def test_trading_cap_is_ten_percent_of_everything_invested(settings):
    p = plan(index_fund_value=300000, trading_money=50000)
    assert invested_total(p) == 350000 and trading_cap(p, settings.invest) == 35000
    assert cap_check(p, settings.invest, 20000, 15000)[0]  # exactly at the cap
    ok, reason = cap_check(p, settings.invest, 20000, 15000.05)
    assert not ok and "over your cap of ₹35,000.00" in reason
    assert not cap_check(None, settings.invest, 0, 1)[0]


def test_amounts_use_indian_digit_grouping():
    assert inr(240000) == "₹2,40,000.00" and inr(12345678.5) == "₹1,23,45,678.50"
    assert inr(999) == "₹999.00" and inr(1000) == "₹1,000.00" and inr(-150000) == "-₹1,50,000.00"
