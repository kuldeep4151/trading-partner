"""Checks for a trade idea, and the blocks on the app's own buys (docs/decisions.md, 2026-12-26)."""

import pytest

from tradeguide.guard import FAIL, PASS, WARN, Account, IdeaError, account_block, check_idea, idea_from_form
from tradeguide.invest import plan_from_form

PLAN = plan_from_form({"monthly_expenses": 40000, "emergency_fund": 240000, "sip_amount": 10000, "sip_day": 5,
                       "index_fund_value": 300000, "trading_money": 50000})  # cap ₹35,000
WATCH = {"RELIANCE", "TCS"}


def account(**changes) -> Account:
    values = dict(plan=PLAN, losses_today=0.0, open_risks=(), losses_since_review=0.0, loss_streak=0,
                  money_in_trades=0.0)
    values.update(changes)
    return Account(**values)


def idea(**changes):
    # A wide stop (9.6% below): with ₹500 risk, Angel One's delivery charges stay under 10% of the
    # risk only when the stop is about this far away (₹20 DP charge, STT both ways, brokerage, GST).
    values = {"symbol": "reliance", "source": "own", "buy_price": "1250", "stop": "1130", "quantity": "4"}
    values.update(changes)
    return idea_from_form(values)


def results(verdict) -> dict:
    return {c.name: c.result for c in verdict.checks}


def test_a_sound_own_idea_is_within_limits_but_never_a_buy(settings):
    v = check_idea(idea(), account(), settings, WATCH, set())
    assert v.allowed and v.title == "Within your limits, but no tested rule supports it"
    assert results(v)["Tested rule"] == WARN
    assert all(r in (PASS, WARN) for r in results(v).values())
    assert v.loss_at_stop == 480 and v.money == 5000 and v.max_quantity == 4


def test_an_app_buy_matches_the_today_screen(settings):
    v = check_idea(idea(source="app"), account(), settings, WATCH, {"RELIANCE"})
    assert v.allowed and v.title == "Matches a buy on the Today screen" and results(v)["Tested rule"] == PASS
    assert results(check_idea(idea(source="app"), account(), settings, WATCH, set()))["Tested rule"] == WARN


@pytest.mark.parametrize("source, words", [("tip", "no tested rule"), ("fno", "93%"), ("intraday", "71%")])
def test_tips_fno_and_intraday_fail(settings, source, words):
    v = check_idea(idea(source=source), account(), settings, WATCH, set())
    assert v.title == "Don't trade" and results(v)["Source"] == FAIL
    assert words in next(c.detail for c in v.checks if c.name == "Source")


def test_no_plan_or_a_short_emergency_fund_fails(settings):
    v = check_idea(idea(), account(plan=None), settings, WATCH, set())
    assert results(v)["Emergency fund"] == FAIL and results(v)["Trading money cap"] == FAIL
    short = plan_from_form({**vars(PLAN), "emergency_fund": 1000, "saved_at": None} | {"sip_day": 5})
    assert results(check_idea(idea(), account(plan=short), settings, WATCH, set()))["Emergency fund"] == FAIL


def test_a_missing_or_wrong_stop_fails_everything_that_needs_it(settings):
    for stop in ("", "1250", "1300"):
        r = results(check_idea(idea(stop=stop), account(), settings, WATCH, set()))
        assert r["Stop-loss"] == r["Loss at the stop"] == r["Daily and total limits"] == r["Charges"] == FAIL


def test_loss_over_500_fails_and_says_the_most_shares(settings):
    v = check_idea(idea(quantity="40"), account(), settings, WATCH, set())
    detail = next(c.detail for c in v.checks if c.name == "Loss at the stop")
    assert results(v)["Loss at the stop"] == FAIL and "at most 4 shares" in detail


def test_daily_limit_total_stop_streak_and_cap(settings):
    r = results(check_idea(idea(), account(losses_today=800), settings, WATCH, set()))
    assert r["Daily and total limits"] == FAIL
    r = results(check_idea(idea(), account(losses_since_review=2000), settings, WATCH, set()))
    assert r["Daily and total limits"] == FAIL
    r = results(check_idea(idea(), account(loss_streak=2), settings, WATCH, set()))
    assert r["Losing streak"] == FAIL
    r = results(check_idea(idea(), account(money_in_trades=31000), settings, WATCH, set()))
    assert r["Trading money cap"] == FAIL  # ₹31,000 + ₹5,000 is over ₹35,000


def test_charges_over_ten_percent_of_the_risk_fail(settings):
    # A usual swing stop (1.2% below, 20 shares, ₹300 at risk) carries about ₹126 of charges: 42%.
    v = check_idea(idea(quantity="20", stop="1235"), account(), settings, WATCH, set())
    assert results(v)["Charges"] == FAIL and v.charges > v.loss_at_stop * 0.4


def test_small_caps_and_a_missing_list_fail(settings):
    assert results(check_idea(idea(symbol="TINYCO"), account(), settings, WATCH, set()))["Large share"] == FAIL
    assert results(check_idea(idea(), account(), settings, set(), set()))["Large share"] == FAIL


def test_bad_input_is_refused_with_a_plain_message():
    with pytest.raises(IdeaError, match="symbol"):
        idea(symbol=" ")
    with pytest.raises(IdeaError, match="where the idea came from"):
        idea(source="friend")
    with pytest.raises(IdeaError, match="whole number"):
        idea(quantity="1.5")
    with pytest.raises(IdeaError, match="above ₹0"):
        idea(buy_price="0")
    with pytest.raises(IdeaError, match="numbers"):
        idea(buy_price="abc")


def test_account_block_for_the_apps_own_buys(settings):
    assert account_block(account(), settings, 10000) is None
    assert "Fill in your plan" in account_block(account(plan=None), settings, 10000)
    assert "losses" in account_block(account(loss_streak=2), settings, 10000)
    assert "over your cap" in account_block(account(money_in_trades=30000), settings, 10000)
