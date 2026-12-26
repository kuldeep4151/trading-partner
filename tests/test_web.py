"""Stage 3 acceptance: the buy, skip, sell and stale-data paths, gating and safety labels."""

import json
import stat
import threading
import urllib.error
import urllib.request
from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from builders import breakout_candles

from tradeguide.data.history import INDIA
from tradeguide.engine import scan_day
from tradeguide.web.advice import ActionError, App, Setup
from tradeguide.invest import plan_from_form
from tradeguide.web.journal import BOUGHT, SKIPPED, Journal
from tradeguide.web.plan_store import PlanStore
from tradeguide.web.prices import ManualPrices, NoBrokerHoldings, NoFeed
from tradeguide.web.server import Screens, make_server
from tradeguide.web.session import SampleSession


class Clock:
    """A Wednesday at 11:00 India time, moved by hand."""

    def __init__(self):
        self.now = datetime(2026, 12, 23, 11, 0, tzinfo=INDIA)

    def __call__(self):
        return self.now

    def tick(self, seconds):
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def sample(settings, tmp_path, clock):
    return SampleSession(settings, tmp_path / "journal-sample.sqlite", clock)


def instruction(session):
    return session.app.state()["instruction"]


# --- buy -------------------------------------------------------------------


def test_buy_path_shows_one_buy_then_records_it(sample):
    assert instruction(sample)["kind"] == "nothing"  # price still below the trigger
    sample.control("buy")
    ins = instruction(sample)
    assert ins["kind"] == "buy"
    assert ins["steps"][0].startswith("Place a limit buy order")
    assert "place the stop-loss" in ins["steps"][1]
    c = ins["confirm"]
    assert set(c) >= {"price", "quantity", "stop", "planned_loss", "limit"}  # confirmed before "I bought it"
    result = sample.app.bought(ins["id"], c["price"], c["quantity"])
    assert result["ok"]
    assert sample.app.journal.status(ins["id"]) == BOUGHT
    [holding] = sample.app.journal.holdings()
    assert holding.stop == c["stop"]
    assert instruction(sample).get("id") != ins["id"]


def test_buy_above_the_highest_price_or_more_shares_is_refused(sample):
    sample.control("buy")
    ins = instruction(sample)
    c = ins["confirm"]
    with pytest.raises(ActionError, match="up to"):
        sample.app.bought(ins["id"], c["price"] + 1, c["quantity"])
    with pytest.raises(ActionError, match="Quantity"):
        sample.app.bought(ins["id"], c["price"], c["quantity"] + 1)


def test_price_too_far_above_the_trigger_shows_no_buy(sample):
    sample.control("too_high")
    state = sample.app.state()
    assert state["instruction"]["kind"] == "nothing"
    assert any("Don't chase" in u["note"] for u in state["upcoming"])


# --- skip ------------------------------------------------------------------


def test_skip_path_keeps_the_signal_in_the_journal(sample):
    sample.control("buy")
    ins = instruction(sample)
    sample.app.skipped(ins["id"])
    assert sample.app.journal.status(ins["id"]) == SKIPPED
    assert instruction(sample).get("id") != ins["id"]
    assert any(j["status"] == SKIPPED for j in sample.app.detail(ins["confirm"]["symbol"])["journal"])


# --- sell ------------------------------------------------------------------


def test_sell_path_cancels_the_stop_then_sells(sample):
    sample.control("buy")
    ins = instruction(sample)
    sample.app.bought(ins["id"], ins["confirm"]["price"], ins["confirm"]["quantity"])
    sample.control("stop")
    sell = instruction(sample)
    assert sell["kind"] == "sell" and sell["reason"] == "stop"
    assert sell["steps"][0].startswith("First cancel the stop-loss or GTT order")
    result = sample.app.sold(int(sell["id"]), sell["confirm"]["price"])
    assert "Result after estimated charges: -₹" in result["message"]
    assert sample.app.journal.holdings() == []
    assert sample.app.journal.closed_trades()[0]["reason"] == "stop"


def test_sells_come_before_buys(sample):
    sample.control("buy")
    first = instruction(sample)
    sample.app.bought(first["id"], first["confirm"]["price"], first["confirm"]["quantity"])
    sample.control("target", first["confirm"]["symbol"])
    for setup in sample.app.setups[1:]:
        sample.control("buy", setup.signal.symbol)
    state = sample.app.state()
    assert state["instruction"]["kind"] == "sell"
    assert state["waiting"] >= 1  # buys queued behind the sell


# --- stale data ----------------------------------------------------------------


def test_stale_prices_say_wait_and_hide_buys(sample, clock):
    sample.control("buy")
    sample.control("stale")
    clock.tick(59)
    assert instruction(sample)["kind"] == "buy"  # 59 seconds is still fresh
    clock.tick(2)
    state = sample.app.state()
    assert state["instruction"]["kind"] == "wait"
    assert state["instruction"]["title"] == "Wait. Don't trade."
    assert state["upcoming"] == [] and state["blocked"] == []
    sample.control("resume")
    assert instruction(sample)["kind"] == "buy"


def test_no_live_feed_in_market_hours_means_wait(settings, tmp_path, clock):
    app = live(settings, tmp_path, clock, prices=NoFeed())
    assert app.state()["instruction"]["kind"] == "wait"
    clock.now = clock.now.replace(hour=18)  # after the close
    assert app.state()["instruction"]["kind"] == "nothing"


# --- gating ----------------------------------------------------------------


FULL_PLAN = {"monthly_expenses": 40000, "emergency_fund": 240000, "sip_amount": 10000, "sip_day": 28,
             "index_fund_value": 600000, "trading_money": 100000}


def live(settings, tmp_path, clock, prices=None, passed=(), placeholder=False, plan=FULL_PLAN):
    candles = breakout_candles()
    [signal] = scan_day(candles, settings, "TEST")
    risk = replace(settings.risk, money_per_trade_is_placeholder=placeholder)
    settings = replace(settings, risk=risk)
    if prices is None:
        prices = ManualPrices(clock)
        prices.set("TEST", signal.trigger + 0.05)
    return App(
        settings=settings, sample=False, setups=[Setup(signal, candles, 1)],
        watchlist=[{"symbol": "TEST", "last_close": 101.0, "date": "2026-03-04"}],
        data_time="Daily candles up to 2026-03-04", journal=Journal(tmp_path / "journal.sqlite"),
        prices=prices, broker=NoBrokerHoldings(), clock=clock, passed_rules=set(passed),
        plan_store=plan_store(tmp_path, clock, plan),
    )


def plan_store(tmp_path, clock, plan):
    store = PlanStore(tmp_path / "plan.sqlite")
    if plan:
        store.save(plan_from_form(plan), clock())
    return store


def test_live_shows_no_buy_until_a_rule_passes_its_final_test(settings, tmp_path, clock):
    state = live(settings, tmp_path, clock).state()
    assert state["instruction"]["kind"] == "nothing"
    assert any("No rule has passed" in n["text"] for n in state["notes"])


def test_live_shows_no_buy_while_money_per_trade_is_a_placeholder(settings, tmp_path, clock):
    state = live(settings, tmp_path, clock, passed={"breakout"}, placeholder=True).state()
    assert state["instruction"]["kind"] == "nothing"
    assert any("placeholder" in n["text"] for n in state["notes"])


def test_live_buy_appears_once_the_rule_passed_and_money_is_set(settings, tmp_path, clock):
    state = live(settings, tmp_path, clock, passed={"breakout"}).state()
    assert state["instruction"]["kind"] == "buy"
    assert state["mode"] == "LIVE"


def test_daily_loss_limit_blocks_a_buy_with_the_reason(settings, tmp_path, clock):
    app = live(settings, tmp_path, clock, passed={"breakout"})
    trade = app.journal.record_buy("OLD|breakout|2026-03-01", "OLD", 10, 100, 90, 120, clock())
    app.journal.record_sell(trade, 10, -900.0, "stop", clock())
    state = app.state()
    assert state["instruction"]["kind"] == "nothing"
    assert "daily limit" in state["blocked"][0]["reason"]


# --- holdings -------------------------------------------------------------------


def test_holdings_mismatch_asks_before_advice(sample):
    sample.control("buy")
    sample.control("mismatch")
    ins = instruction(sample)
    assert ins["kind"] == "holdings" and "Angel One has 5" in ins["why"][0]
    sample.app.holdings_ok()
    assert instruction(sample)["kind"] == "buy"


# --- labels and storage ------------------------------------------------------------


def test_every_screen_says_sample_data_and_the_data_time(sample):
    state = sample.app.state()
    assert state["mode"] == "SAMPLE DATA" and state["data_time"]
    assert any("for trying the screens only" in n["text"] for n in state["notes"] if n["tone"] == "sample")
    detail = sample.app.detail(state["watching"][0]["symbol"])
    assert detail["mode"] == "SAMPLE DATA" and detail["data_time"]
    assert "not predictions" in state["upcoming_note"]


def test_detail_has_levels_rules_and_what_would_prove_it_wrong(sample):
    setup = sample.app.setups[0]
    d = sample.app.detail(setup.signal.symbol)
    assert d["candles"] and d["signal"]["checks"] and d["signal"]["disproved_if"]
    assert d["signal"]["stop"] < d["signal"]["trigger"] < d["signal"]["target"]


def test_journal_is_readable_by_you_only(tmp_path):
    path = tmp_path / "journal.sqlite"
    Journal(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


# --- server --------------------------------------------------------------------------


@pytest.fixture
def server(sample):
    srv = make_server(Screens(sample.app, sample), port=0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def call(srv, path, body=None, headers=None):
    url = f"http://127.0.0.1:{srv.server_address[1]}{path}"
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            return res.status, res.headers, res.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()


def test_server_listens_on_this_computer_only(server):
    assert server.server_address[0] == "127.0.0.1"


def test_server_serves_the_screens_and_the_state(server):
    status, headers, body = call(server, "/")
    assert status == 200 and b"Why?" in body and "default-src 'self'" in headers["Content-Security-Policy"]
    status, _, body = call(server, "/api/state")
    assert status == 200 and json.loads(body)["mode"] == "SAMPLE DATA"
    status, _, body = call(server, "/detail")
    assert status == 200 and b"Journal" in body


def test_server_click_through_buy_and_sell(server):
    assert call(server, "/api/sample", {"action": "buy"})[0] == 200
    ins = json.loads(call(server, "/api/state")[2])["instruction"]
    status, _, body = call(server, "/api/bought", {"id": ins["id"], "price": ins["confirm"]["price"], "quantity": ins["confirm"]["quantity"]})
    assert status == 200, body
    call(server, "/api/sample", {"action": "target", "symbol": ins["confirm"]["symbol"]})
    sell = json.loads(call(server, "/api/state")[2])["instruction"]
    assert sell["kind"] == "sell"
    assert call(server, "/api/sold", {"id": sell["id"], "price": sell["confirm"]["price"]})[0] == 200


def test_server_refuses_other_hosts_and_other_sites(server):
    assert call(server, "/api/state", headers={"Host": "evil.example"})[0] == 403
    assert call(server, "/api/skip", {"id": "x"}, headers={"Origin": "https://evil.example"})[0] == 403


def test_sample_controls_do_not_exist_outside_the_sample_session(settings, tmp_path, clock):
    srv = make_server(Screens(live(settings, tmp_path, clock)), port=0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        assert call(srv, "/api/sample", {"action": "buy"})[0] == 403
    finally:
        srv.shutdown()
        srv.server_close()


def test_every_page_loads_only_its_own_files_and_nothing_inline(server):
    import re

    for page in ("/", "/plan", "/check", "/review", "/learn", "/detail", "/momentum"):
        status, _, body = call(server, page)
        html = body.decode()
        assert status == 200
        assert "<style" not in html and " style=" not in html  # the security policy blocks inline styles
        assert not re.search(r"<script(?![^>]*\bsrc=)", html)  # and inline scripts
        for path in re.findall(r'(?:src|href)="(/static/[^"]+)"', html):
            assert call(server, path)[0] == 200, path


def test_state_says_whether_the_market_is_open(settings, tmp_path, clock):
    app = live(settings, tmp_path, clock)
    assert app.state()["market_open"] is True
    clock.now = clock.now.replace(hour=18)
    assert app.state()["market_open"] is False


def test_buy_confirmation_carries_the_trigger_for_checking_the_price(sample):
    sample.control("buy")
    c = instruction(sample)["confirm"]
    assert c["trigger"] < c["price"]  # the form accepts a price above the trigger and up to the highest buy


def test_bad_requests_get_a_plain_error(server):
    status, _, body = call(server, "/api/bought", {"id": "nope", "price": 1, "quantity": 1})
    assert status == 400 and "not on the screen" in json.loads(body)["error"]



# --- momentum page ---------------------------------------------------------------


def test_momentum_page_is_served_and_linked_from_both_screens(server):
    status, _, body = call(server, "/momentum")
    assert status == 200 and b"Momentum (monthly)" in body
    for page in ("/", "/detail"):
        assert b'href="/momentum"' in call(server, page)[2]
    status, _, body = call(server, "/api/momentum")
    data = json.loads(body)
    assert status == 200 and data["instructions"] == [] and data["mode"] == "SAMPLE DATA"


def test_momentum_gives_no_instructions_until_it_passes_and_its_capital_is_set(settings, tmp_path, clock):
    from dataclasses import replace

    from tradeguide.web.momentum import momentum_view

    now = clock()
    record = tmp_path / "momentum-final-test.json"
    summary = tmp_path / "summary.json"
    view = lambda s: momentum_view(s, now, sample=False, final_record=record, summary=summary)
    assert view(settings)["status"]["kind"] == "info"  # not tested yet
    record.write_text('{"data_through": "2026-12-23", "passed": {"momentum-D": false}}')
    assert view(settings)["status"]["kind"] == "blocked"
    record.write_text('{"data_through": "2026-12-23", "passed": {"momentum-D": true}}')
    assert view(settings)["status"]["kind"] == "blocked"  # capital still a placeholder
    real = replace(settings, momentum=replace(settings.momentum, capital_is_placeholder=False))
    ready = view(real)
    assert ready["status"]["kind"] == "ready" and ready["instructions"] == []  # live prices come in stage 4
    assert ready["final"]["passed"] is True and ready["final"]["data_through"] == "2026-12-23"


def test_paper_timeline_moves_on_as_the_test_runs():
    from tradeguide.web.momentum import paper_timeline

    states = lambda paper: [step["state"] for step in paper_timeline(paper, 36)]
    assert states(None) == ["next", "later", "later", "later"]
    assert states({"status": "waiting"}) == ["done", "next", "later", "later"]
    assert states({"status": "running"}) == ["done", "done", "next", "later"]
    assert "36 monthly returns" in paper_timeline(None, 36)[-1]["detail"]


def test_next_rebalance_is_the_last_weekday_of_the_month():
    from datetime import date

    from tradeguide.web.momentum import last_weekday_of_month

    assert last_weekday_of_month(date(2026, 5, 10)) == date(2026, 5, 29)  # 31 May 2026 is a Sunday
    assert last_weekday_of_month(date(2026, 12, 1)) == date(2026, 12, 31)


# --- your plan and the guardrails (docs/decisions.md, 2026-12-26) -------------------------


def test_app_buys_need_a_plan_and_a_full_emergency_fund(settings, tmp_path, clock):
    state = live(settings, tmp_path, clock, passed={"breakout"}, plan=None).state()
    assert state["instruction"]["kind"] == "nothing" and "Fill in your plan" in state["blocked"][0]["reason"]
    short = live(settings, tmp_path / "b", clock, passed={"breakout"}, plan={**FULL_PLAN, "emergency_fund": 1000})
    assert "emergency fund" in short.state()["blocked"][0]["reason"]


def test_the_trading_money_cap_blocks_an_app_buy(settings, tmp_path, clock):
    small = {**FULL_PLAN, "index_fund_value": 1000, "trading_money": 1000}  # cap ₹200
    state = live(settings, tmp_path, clock, passed={"breakout"}, plan=small).state()
    assert state["instruction"]["kind"] == "nothing" and "over your cap" in state["blocked"][0]["reason"]


def test_a_due_sip_is_an_instruction_until_recorded(sample):
    assert instruction(sample)["kind"] == "nothing"  # the sample's SIP for this month is already recorded
    sample.control("sip_due")
    ins = instruction(sample)
    assert ins["kind"] == "invest" and ins["confirm"]["month"] == "2026-12" and ins["confirm"]["amount"] == 10000
    result = sample.app.invested("2026-12", 12000)
    assert "₹12,000.00 invested for December 2026" in result["message"]
    assert instruction(sample)["kind"] == "nothing"
    with pytest.raises(ActionError, match="already recorded"):
        sample.app.invested("2026-12", 10000)
    with pytest.raises(ActionError, match="this month"):
        sample.app.invested("2026-11", 10000)


def test_a_sip_comes_first_when_prices_are_stale(sample, clock):
    sample.control("sip_due")
    sample.control("stale")
    clock.tick(61)
    state = sample.app.state()
    assert state["instruction"]["kind"] == "invest" and state["waiting"] == 1  # then "Wait. Don't trade."
    sample.app.invested("2026-12", 10000)
    assert instruction(sample)["kind"] == "wait"


def test_order_is_sells_then_sip_then_buys(sample):
    sample.control("buy")
    first = instruction(sample)
    sample.app.bought(first["id"], first["confirm"]["price"], first["confirm"]["quantity"])
    sample.control("stop", first["confirm"]["symbol"])
    sample.control("sip_due")
    for setup in sample.app.setups[1:]:
        sample.control("buy", setup.signal.symbol)
    assert instruction(sample)["kind"] == "sell"
    sell = instruction(sample)
    sample.app.sold(int(sell["id"]), sell["confirm"]["price"])
    assert instruction(sample)["kind"] == "invest"
    sample.app.invested("2026-12", 10000)
    assert instruction(sample)["kind"] == "buy"


def test_a_losing_streak_pauses_buys_until_you_review(sample):
    sample.control("losses")
    sample.control("buy")
    state = sample.app.state()
    assert state["instruction"]["kind"] == "nothing" and "losses" in state["blocked"][0]["reason"]
    assert state["guard"]["pause"]["can_review"] and state["guard"]["streak"]["count"] == 2
    with pytest.raises(ActionError, match="at least 20 characters"):
        sample.app.reviewed("bad luck")
    sample.app.reviewed("I bought before the close confirmed; I will wait for it next time.")
    state = sample.app.state()
    assert state["guard"]["pause"] is None and state["instruction"]["kind"] == "buy"
    assert sample.app.journal.reviews()[0]["note"].startswith("I bought before")
    with pytest.raises(ActionError, match="not paused"):
        sample.app.reviewed("Nothing went wrong this time at all, honestly.")


def test_a_review_waits_for_the_next_trading_day(settings, tmp_path, clock):
    app = live(settings, tmp_path, clock)
    for n in range(2):
        trade = app.journal.record_buy(f"own|X|{n}", "TEST", 10, 100, 96, 108, clock())
        app.journal.record_sell(trade, 96, -45.0, "stop", clock())
    pause = app.state()["guard"]["pause"]
    assert pause and not pause["can_review"] and pause["review_from"] == "2026-12-24"
    with pytest.raises(ActionError, match="from 2026-12-24"):
        app.reviewed("Both stops were too tight for how much the share moves.")
    clock.now = clock.now + timedelta(days=1)
    assert app.reviewed("Both stops were too tight for how much the share moves.")["ok"]


def test_the_two_thousand_stop_also_waits_for_a_review(settings, tmp_path, clock):
    app = live(settings, tmp_path, clock)
    trade = app.journal.record_buy("own|X|0", "TEST", 100, 100, 80, 140, clock() - timedelta(days=3))
    app.journal.record_sell(trade, 79, -2100.0, "stop", clock() - timedelta(days=2))
    pause = app.state()["guard"]["pause"]
    assert pause and "₹2,000.00 stop" in pause["reason"] and pause["can_review"]


def test_check_a_trade_logs_every_check_and_can_record_the_trade(server):
    status, _, body = call(server, "/api/check", {"symbol": "DEMOA", "source": "tip", "buy_price": 700,
                                                  "stop": 640, "quantity": 7})
    verdict = json.loads(body)
    assert status == 200 and verdict["title"] == "Don't trade" and not verdict["allowed"]
    assert any(c["name"] == "Source" and c["result"] == "fail" for c in verdict["checks"])
    recent = json.loads(call(server, "/api/check")[2])["recent"]
    assert recent[0]["symbol"] == "DEMOA" and recent[0]["verdict"] == "Don't trade"
    status, _, body = call(server, "/api/check", {"symbol": "DEMOA", "source": "own", "buy_price": "x"})
    assert status == 400 and "numbers" in json.loads(body)["error"]
    status, _, body = call(server, "/api/placed", {"symbol": "DEMOA", "source": "own", "buy_price": 700,
                                                   "stop": 640, "quantity": 7})
    assert status == 200 and "Today tracks it" in json.loads(body)["message"]
    holding = json.loads(call(server, "/api/state")[2])["holdings"][0]
    assert holding["symbol"] == "DEMOA" and holding["stop"] == 640 and holding["target"] == 820
    assert call(server, "/api/sold", {"id": holding["trade_id"], "price": 710})[0] == 200  # sold early, by hand
    assert call(server, "/api/placed", {"symbol": "DEMOA", "source": "own", "buy_price": 700, "stop": "",
                                        "quantity": 7})[0] == 400


def test_the_plan_screen_saves_and_explains_your_figures(server):
    view = json.loads(call(server, "/api/plan")[2])
    assert view["plan"]["sip_day"] == 1 and view["emergency"]["ok"] and view["trading"]["cap"] == 70000
    assert any("direct plan" in point for point in view["fund_points"]) and "0.22%" in view["fund_points"][2]
    status, _, body = call(server, "/api/plan", {**FULL_PLAN, "sip_day": 31})
    assert status == 400 and "1 to 28" in json.loads(body)["error"]
    status, _, body = call(server, "/api/plan", {**FULL_PLAN, "emergency_fund": 100000})
    saved = json.loads(body)["view"]
    assert status == 200 and not saved["emergency"]["ok"] and saved["emergency"]["target"] == 240000


def test_plan_file_is_readable_by_you_only(tmp_path):
    PlanStore(tmp_path / "plan.sqlite")
    assert stat.S_IMODE((tmp_path / "plan.sqlite").stat().st_mode) == 0o600


def test_every_screen_links_every_other_screen(server):
    pages = ("/", "/plan", "/check", "/review", "/detail", "/momentum", "/learn")
    for page in pages:
        body = call(server, page)[2]
        assert all(f'href="{other}"'.encode() in body for other in pages), page


def test_delete_plan_removes_only_the_plan_files(tmp_path, monkeypatch):
    from tradeguide.data import __main__ as cli
    from tradeguide.web import plan_store

    plan, sample = tmp_path / "plan.sqlite", tmp_path / "plan-sample.sqlite"
    market = tmp_path / "market.sqlite"
    for path in (plan, sample, market):
        path.write_bytes(b"x")
    monkeypatch.setattr(plan_store, "PLAN_PATH", plan)
    monkeypatch.setattr(plan_store, "SAMPLE_PLAN_PATH", sample)
    assert cli.main(["delete", "--plan", "--yes"]) == 0
    assert not plan.exists() and not sample.exists() and market.exists()


# --- lessons and the monthly review (docs/decisions.md, 2026-12-26) ---------------------------


def test_each_instruction_links_its_lesson(sample):
    assert instruction(sample)["learn"]["href"] == "/learn#nothing-to-do"
    sample.control("buy")
    assert instruction(sample)["learn"]["href"] == "/learn#risk-per-trade"
    sample.control("sip_due")
    assert instruction(sample)["learn"]["slug"] == "index-fund-sip"


def test_failed_checks_link_the_lesson_that_explains_them(server):
    verdict = json.loads(call(server, "/api/check", {"symbol": "DEMOA", "source": "fno", "buy_price": 700,
                                                     "stop": 690, "quantity": 7})[2])
    learn = {c["name"]: c["learn"]["slug"] for c in verdict["checks"]}
    assert learn["Source"] == "tips-fno-intraday" and learn["Charges"] == "costs" and learn["Stop-loss"] == "stop-loss"


def test_fixed_lesson_links_use_the_lessons_real_titles():
    import re
    from html import unescape
    from importlib import resources

    from tradeguide.web.lessons import BY_SLUG

    static = resources.files("tradeguide.web").joinpath("static")
    found = 0
    for page in static.iterdir():
        if page.name.endswith(".html"):
            for slug, inner in re.findall(r'<a class="learn-link" href="/learn#([a-z-]+)">(.*?)</a>', page.read_text()):
                assert unescape(re.sub(r"<[^>]+>", "", inner)).strip() == BY_SLUG[slug].title, (page.name, slug)
                found += 1
    assert found >= 8


def test_lessons_api(server):
    data = json.loads(call(server, "/api/lessons")[2])
    assert data["mode"] == "SAMPLE DATA" and len(data["lessons"]) == 12
    assert data["lessons"][7]["sources"][0]["url"].startswith("https://www.sebi.gov.in/")


def test_monthly_review_of_the_sample_session(server):
    call(server, "/api/sample", {"action": "losses"})
    r = json.loads(call(server, "/api/review")[2])
    assert r["month"] == r["months"][0] and r["sip"]["recorded"] == 10000
    assert r["totals"]["count"] >= 1 and r["totals"]["net"] < 0
    assert not r["index_available"]  # the sample session has no index prices
    assert any("after charges" in n["text"] for n in r["notes"])
    status, _, body = call(server, "/api/review?month=2026-13")
    assert status == 400 and "YYYY-MM" in json.loads(body)["error"]


def test_review_compares_with_the_stored_index(settings, tmp_path, clock):
    import pandas as pd

    app = live(settings, tmp_path, clock)
    app.index_closes = lambda: pd.Series([100.0, 110.0], index=pd.to_datetime(["2026-12-21", "2026-12-23"]))
    trade = app.journal.record_buy("own|TEST|x", "TEST", 10, 100, 96, 108, clock() - timedelta(days=2))
    app.journal.record_sell(trade, 104, 20.0, "other", clock())
    r = app.review_view("2026-12")
    assert r["trades"][0]["index_move"] == 100.0 and r["index_available"]  # ₹1,000 moved with the index's 10%
