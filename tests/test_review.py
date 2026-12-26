"""The monthly review (docs/decisions.md, 2026-12-26): worked out from the journal, no score."""

from datetime import date

import pandas as pd

from tradeguide.invest import plan_from_form
from tradeguide.review import exit_label, index_move, monthly, months_with_activity, trade_source

PLAN = plan_from_form({"monthly_expenses": 40000, "emergency_fund": 240000, "sip_amount": 10000, "sip_day": 5,
                       "index_fund_value": 600000, "trading_money": 100000})


def trade(n, signal_id, bought, sold, buy=100.0, sold_price=96.0, qty=10, net=-46.0, reason="stop", stop=96.0):
    return {"id": n, "signal_id": signal_id, "symbol": "TCS", "quantity": qty, "buy_price": buy, "stop": stop,
            "target": 108.0, "bought_at": bought, "sold_price": sold_price, "sold_at": sold, "net": net, "reason": reason}


TRADES = [
    trade(1, "TCS|breakout|2026-12-01", "2026-12-02T10:00:00+05:30", "2026-12-04T15:00:00+05:30"),
    trade(2, "own|TCS|2026-12-07T10:00:00+05:30", "2026-12-07T10:00:00+05:30", "2026-12-21T15:00:00+05:30",
          sold_price=104.0, net=29.5, reason="other"),
    trade(3, "tip|TCS|2026-12-22T10:00:00+05:30", "2026-12-22T10:00:00+05:30", "2026-12-23T11:00:00+05:30",
          sold_price=101.0, net=-12.0, reason="other"),
    trade(4, "own|TCS|2026-11-03T10:00:00+05:30", "2026-11-03T10:00:00+05:30", "2026-11-05T15:00:00+05:30"),
]
CHECKS = [{"at": "2026-12-22T09:59:00+05:30", "symbol": "TCS", "source": "tip", "buy_price": 100.0, "stop": 96.0,
           "quantity": 10, "verdict": "Don't trade", "failed": "Source"},
          {"at": "2026-12-07T09:59:00+05:30", "symbol": "TCS", "source": "own", "buy_price": 100.0, "stop": 96.0,
           "quantity": 10, "verdict": "Within your limits, but no tested rule supports it", "failed": ""}]
SIGNALS = [{"signal_date": "2026-12-01", "status": "bought"}, {"signal_date": "2026-12-10", "status": "skipped"},
           {"signal_date": "2026-11-20", "status": "expired"}]
REVIEWS = [{"at": "2026-12-08T09:00:00+05:30", "note": "Stops too tight."}]
SIPS = [{"month": "2026-11", "amount": 10000.0, "recorded_at": "x"}, {"month": "2026-12", "amount": 12000.0,
                                                                     "recorded_at": "y"}]
TODAY = date(2026, 12, 26)


def december(closes=None, **changes):
    args = dict(month="2026-12", today=TODAY, trades=TRADES, signals=SIGNALS, checks=CHECKS, reviews=REVIEWS,
                sips=SIPS, plan=PLAN, closes=closes, max_holding_days=10)
    args.update(changes)
    return monthly(**args)


def test_trades_closed_in_the_month_with_charges_and_how_they_ended():
    r = december()
    assert [t["source"] for t in r["trades"]] == ["App signal (Breakout)", "My own idea",
                                                  "A tip (a friend, TV, YouTube, Telegram, a website)"]
    assert [t["exit"] for t in r["trades"]] == ["Stop-loss", "Time limit", "Sold early, by hand"]
    assert r["trades"][0]["charges"] == 6.0  # ₹40 lost before charges, ₹46 after
    t = r["totals"]
    assert (t["count"], t["wins"], t["losses"]) == (3, 1, 2) and t["net"] == -28.5
    assert t["charges"] == 38.5  # ₹6 + ₹10.50 + ₹22


def test_what_the_rules_said_and_what_you_did():
    r = december()
    assert r["signals"]["bought"] == 1 and r["signals"]["skipped"] == 1 and r["signals"]["expired"] == 0
    assert r["checks"] == {"total": 2, "dont": 1, "within": 1, "matches": 0}
    assert [a["bought"] for a in r["after_dont"]] == ["2026-12-22"]  # the tip, placed after "Don't trade"
    assert r["reviews"] == REVIEWS and r["sip"]["recorded"] == 12000 and r["sip"]["streak"] == 2


def test_notes_are_plain_sentences_from_the_numbers():
    texts = [n["text"] for n in december()["notes"]]
    assert "You invested ₹12,000.00 in your index fund in December 2026." in texts
    assert "Your 3 closed trades lost ₹28.50 after charges." in texts
    assert "1 trade was placed after a “Don't trade” verdict." in texts
    assert "1 trade was sold by hand before the stop, target or time limit." in texts
    november = monthly("2026-11", TODAY, TRADES, SIGNALS, CHECKS, REVIEWS, [], PLAN, None, 10)
    assert "No SIP was recorded for November 2026." in [n["text"] for n in november["notes"]]
    quiet = december(trades=[], checks=[], reviews=[], sips=[], today=date(2026, 12, 3))
    assert [n["text"] for n in quiet["notes"]] == ["Your SIP of ₹10,000.00 is due on day 5.",
                                                   "No trades closed this month."]


def test_the_index_fund_on_the_same_money_and_days():
    closes = pd.Series([20000.0, 20200.0, 20400.0], index=pd.to_datetime(["2026-12-02", "2026-12-04", "2026-12-21"]))
    assert index_move(closes, 1000, date(2026, 12, 2), date(2026, 12, 4)) == 10.0
    assert index_move(closes, 1000, date(2026, 12, 3), date(2026, 12, 21)) == 20.0  # last close on or before each day
    assert index_move(closes, 1000, date(2026, 12, 2), date(2026, 12, 23)) is None  # not stored yet
    r = december(closes)
    assert r["totals"]["index_move"] == 19.9 and r["totals"]["index_covered"] == 2  # ₹10 + ₹9.90; the tip is too recent
    assert any("for the 2 trades the stored prices reach" in n["text"] for n in r["notes"])


def test_sources_exits_and_months():
    assert trade_source("RELIANCE|hammer|2026-12-01") == "App signal (Hammer at support)"
    assert trade_source("fno|X|t") == "Futures or options (F&O)" and trade_source("sample-loss|t") == "Other"
    assert exit_label("other", 10, 10) == "Time limit" and exit_label("other", 3, 10) == "Sold early, by hand"
    assert months_with_activity(date(2027, 1, 2), TRADES, SIGNALS, CHECKS, REVIEWS, SIPS) == ["2027-01", "2026-12",
                                                                                              "2026-11"]
