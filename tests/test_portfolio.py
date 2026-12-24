import pandas as pd

from tradeguide.backtest.costs import Charges
from tradeguide.backtest.portfolio import ALREADY_HELD, DAILY_LIMIT, PAUSED, run_portfolio
from tradeguide.backtest.simulate import ExitReason, Trade

NO_CHARGES = Charges(0, 0, 0, 0, 0, 0, 0, 0)


def trade(symbol, entry, exit_, net=0.0, planned=400.0):
    """10 shares bought at 100 with a stop at 60, so the risk at entry is ₹400."""
    return Trade(
        symbol=symbol,
        pattern="breakout",
        signal_date=pd.Timestamp(entry) - pd.Timedelta(days=1),
        entry_date=pd.Timestamp(entry),
        exit_date=pd.Timestamp(exit_),
        quantity=10,
        entry_price=100.0,
        exit_price=100.0 + net / 10,
        stop=60.0,
        target=180.0,
        exit_reason=ExitReason.TIME,
        planned_loss=planned,
        charges=NO_CHARGES,
    )


def test_a_third_open_trade_would_break_the_daily_limit(settings):
    trades = [trade(s, "2026-03-02", "2026-03-10") for s in ("AAA", "BBB", "CCC")]
    result = run_portfolio(trades, settings.risk)
    assert [t.symbol for t in result.taken] == ["AAA", "BBB"]  # ₹400 + ₹400 = ₹800; a third makes ₹1,200
    assert [(s.trade.symbol, s.reason) for s in result.skipped] == [("CCC", DAILY_LIMIT)]


def test_a_share_already_held_is_not_bought_again(settings):
    result = run_portfolio([trade("AAA", "2026-03-02", "2026-03-10"), trade("AAA", "2026-03-04", "2026-03-06")], settings.risk)
    assert [s.reason for s in result.skipped] == [ALREADY_HELD]


def test_todays_losses_count_against_the_daily_limit(settings):
    trades = [trade("AAA", "2026-03-02", "2026-03-05", net=-700), trade("BBB", "2026-03-05", "2026-03-10")]
    result = run_portfolio(trades, settings.risk)
    assert [s.trade.symbol for s in result.skipped] == ["BBB"]  # ₹700 lost today + ₹400 > ₹1,000


def test_total_stop_pauses_the_rest_of_the_day_then_resumes(settings):
    losers = [trade(s, f"2026-03-0{d}", f"2026-03-0{d + 1}", net=-700) for s, d in (("AAA", 2), ("BBB", 4), ("CCC", 6))]
    same_day = trade("DDD", "2026-03-07", "2026-03-09")
    next_day = trade("EEE", "2026-03-09", "2026-03-11")
    result = run_portfolio([*losers, same_day, next_day], settings.risk)
    assert result.pauses == (pd.Timestamp("2026-03-07").date(),)  # ₹2,100 lost by then
    assert [(s.trade.symbol, s.reason) for s in result.skipped] == [("DDD", PAUSED)]
    assert "EEE" in [t.symbol for t in result.taken]


def test_peak_capital_is_the_most_money_in_open_trades(settings):
    trades = [trade("AAA", "2026-03-02", "2026-03-06"), trade("BBB", "2026-03-04", "2026-03-10")]
    assert run_portfolio(trades, settings.risk).peak_capital == 2_000.0
