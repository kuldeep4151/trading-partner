from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest

from tradeguide.backtest.costs import Charges, one_side_charges, round_trip_charges
from tradeguide.backtest.momentum import Sale, longest_below_peak, simulate, worst_fall
from tradeguide.data.watchlist import load_watchlist
from tradeguide.membership import Change, Membership, load_membership
from tradeguide.momentum import FILTERED, PLAIN, market_ok, ranking, rebalance, score

# --- membership -------------------------------------------------------------


def test_project_history_gives_50_members_every_month_2011_to_2022():
    membership = load_membership({w.symbol for w in load_watchlist()})
    for month_end in pd.date_range("2011-01-31", "2022-12-31", freq="ME"):
        assert len(membership.on(month_end.date())) == 50, month_end


def test_a_change_takes_effect_on_its_date():
    membership = load_membership({w.symbol for w in load_watchlist()})
    before, on = membership.on(date(2017, 9, 28)), membership.on(date(2017, 9, 29))
    assert "ACC" in before and "BAJFINANCE" not in before
    assert "BAJFINANCE" in on and "ACC" not in on


def test_undoing_a_change_that_does_not_fit_is_reported():
    today = {f"S{i:02}" for i in range(50)}
    m = Membership(today, [Change(date(2020, 1, 1), added="NOT_A_MEMBER", removed="OLD")])
    assert any("NOT_A_MEMBER" in p for p in m.problems)


def test_membership_built_backwards_from_today():
    today = {f"S{i:02}" for i in range(49)} | {"NEW"}
    m = Membership(today, [Change(date(2020, 6, 1), added="NEW", removed="OLD")])
    assert "OLD" in m.on(date(2020, 5, 29)) and "NEW" not in m.on(date(2020, 5, 29))
    assert "NEW" in m.on(date(2020, 6, 1))
    assert m.ever(date(2020, 1, 1), date(2020, 12, 31)) == today | {"OLD"}


# --- score, ranking, rebalance ----------------------------------------------


def test_score_skips_the_latest_month(settings):
    s = replace(settings.momentum, lookback_days=10, skip_days=2)
    closes = np.array([100.0] * 5 + [100, 101, 102, 103, 104, 110, 120, 500, 900.0])
    t = len(closes) - 1  # 13: span is days 3..11
    assert score(closes, t, s) == pytest.approx(120 / 100 - 1)
    closes[-2:] = [1, 1]  # the skipped days do not matter
    assert score(closes, t, s) == pytest.approx(0.20)


def test_score_needs_a_full_year(settings):
    s = replace(settings.momentum, lookback_days=10, skip_days=2)
    assert np.isnan(score(np.array([100.0] * 9), 8, s))


def test_steady_score_divides_by_volatility(settings):
    s = replace(settings.momentum, lookback_days=4, skip_days=0)
    closes = np.array([100.0, 101, 103, 102, 104])
    daily = np.diff(closes) / closes[:-1]
    assert score(closes, 4, s, steady=True) == pytest.approx(0.04 / np.std(daily, ddof=1))


def test_ranking_uses_members_only_best_first(settings):
    s = replace(settings.momentum, lookback_days=2, skip_days=0)
    closes = pd.DataFrame({"A": [100, 105, 110.0], "B": [100, 110, 130.0], "C": [100, 90, 80.0], "D": [100, 200, 400.0]})
    assert ranking(closes, 2, {"A", "B", "C"}, s, steady=False) == ["B", "A", "C"]


def test_rebalance_keeps_rank_11_to_20_sells_below_20_and_leavers(settings):
    s = settings.momentum
    ranked = [f"R{i:02}" for i in range(1, 31)]  # R01 is best
    members = set(ranked)
    held = {"R01", "R15", "R25", "GONE"}
    rb = rebalance(held, ranked, members, s)
    assert set(rb.sells) == {"R25", "GONE"}
    assert "left the index" in rb.reasons["GONE"]
    assert rb.buys == tuple(f"R{i:02}" for i in range(2, 10))  # 8 free slots, filled from the top 10 not held


def test_market_filter(settings):
    closes = np.array([100.0] * 199 + [110.0])
    assert market_ok(closes, 199, 200) is True
    assert market_ok(np.array([100.0] * 199 + [90.0]), 199, 200) is False
    assert market_ok(closes, 150, 200) is None


# --- costs and tax ------------------------------------------------------------


def test_one_side_charges_add_up_to_the_round_trip(settings):
    c = settings.costs
    buy, sell = one_side_charges(50_000, True, c), one_side_charges(51_000, False, c)
    assert buy.stamp_duty == 7.5 and sell.stamp_duty == 0
    assert buy.dp == 0 and sell.dp == 20
    assert buy.total + sell.total == pytest.approx(round_trip_charges(50_000, 51_000, c).total, abs=0.05)


def test_sale_tax_basis_leaves_out_stt_and_uses_holding_time():
    buy = Charges(20, 50, 1.5, 0.05, 0, 7.5, 0, 3.9)
    sell = Charges(20, 51, 1.6, 0.05, 0, 0, 20, 7.5)
    sale = Sale("X", 10, date(2020, 1, 1), date(2021, 1, 2), 50_000, 51_000, buy, sell, "test")
    assert sale.long_term
    assert sale.taxable_gain == pytest.approx(1_000 - (buy.total - 50) - (sell.total - 51))
    assert not Sale("X", 10, date(2020, 1, 1), date(2020, 12, 31), 1, 1, buy, sell, "test").long_term


# --- simulation ---------------------------------------------------------------


def panel(prices: dict[str, list[float]], start="2026-01-01"):
    days = pd.bdate_range(start, periods=len(next(iter(prices.values()))))
    closes = pd.DataFrame(prices, index=days)
    return closes.copy(), closes  # opens equal closes for simplicity


def test_simulation_holds_the_leader_and_switches_when_it_drops(settings):
    s = replace(settings, momentum=replace(settings.momentum, holdings=1, exit_rank=1, lookback_days=5, skip_days=0,
                                           capital=100_000))
    n = 80
    a = list(np.linspace(100, 200, n))  # steady winner
    b = list(np.linspace(100, 120, 40)) + list(np.linspace(130, 400, 40))  # takes over later
    opens, closes = panel({"A": a, "B": b})
    run = simulate(PLAIN, "test", opens, closes, np.full(n, 1.0), lambda d: frozenset({"A", "B"}), {}, s,
                   closes.index[0].date())
    bought = [lot.symbol for lot in run.buys]
    assert bought[0] == "A" and "B" in bought
    assert run.final_value > 0 and run.charges > 0
    assert all(s.sold >= s.bought for s in run.sales)


def test_market_filter_variant_holds_cash_below_the_average(settings):
    s = replace(settings, momentum=replace(settings.momentum, holdings=1, lookback_days=5, skip_days=0,
                                           market_average_days=10, capital=100_000))
    n = 60
    opens, closes = panel({"A": list(np.linspace(100, 160, n))})
    falling_index = np.linspace(200, 100, n)
    run = simulate(FILTERED, "test", opens, closes, falling_index, lambda d: frozenset({"A"}), {}, s,
                   closes.index[0].date())
    assert run.buys == [] and run.final_value == 100_000


def test_worst_fall_and_time_below_peak():
    equity = pd.Series([100, 120, 90, 95, 130, 125.0], index=pd.bdate_range("2026-01-01", periods=6))
    assert worst_fall(equity) == (30.0, 25.0)
    assert longest_below_peak(equity)[0] == 2


# --- variants D, E, F and the risk pause --------------------------------------


def test_52_week_high_score_is_close_over_highest_close(settings):
    from tradeguide.momentum import high_score

    s = replace(settings.momentum, high_days=5)
    closes = np.array([90.0, 100, 120, 110, 105, 108])
    assert high_score(closes, 5, s) == pytest.approx(108 / 120)  # days 1..5
    assert np.isnan(high_score(closes, 3, s))  # needs 5 days


def test_absolute_momentum_leaves_out_shares_that_fell(settings):
    s = replace(settings.momentum, lookback_days=3, skip_days=0)
    up, down = [100.0, 102, 104, 106], [100.0, 99, 98, 97]
    closes = pd.DataFrame({"UP": up, "DOWN": down})
    assert ranking(closes, 3, {"UP", "DOWN"}, s) == ["UP", "DOWN"]
    assert ranking(closes, 3, {"UP", "DOWN"}, s, positive_only=True) == ["UP"]


def test_invested_share_scales_to_the_volatility_target_and_never_borrows(settings):
    from tradeguide.momentum import invested_share

    s = replace(settings.momentum, vol_days=60, vol_target_pct=12.0)
    rng = np.random.default_rng(1)
    calm = pd.DataFrame({"A": 100 * np.cumprod(1 + rng.normal(0, 0.002, 80))})
    wild = pd.DataFrame({"A": 100 * np.cumprod(1 + rng.normal(0, 0.03, 80))})
    assert invested_share(calm, 79, {"A"}, s) == 1.0  # about 3% a year: capped at 100%
    share = invested_share(wild, 79, {"A"}, s)
    daily = wild["A"].iloc[19:80].pct_change().dropna()
    assert share == pytest.approx(0.12 / (daily.std() * np.sqrt(252)), rel=1e-6)
    assert share < 0.5


def test_volatility_managed_variant_keeps_money_in_cash_when_prices_swing(settings):
    from tradeguide.momentum import MANAGED

    s = replace(settings, momentum=replace(settings.momentum, holdings=1, exit_rank=1, lookback_days=5, skip_days=0,
                                           vol_days=20, capital=100_000))
    rng = np.random.default_rng(7)
    n = 90
    wild = list(100 * np.cumprod(1 + 0.004 + rng.normal(0, 0.04, n)))
    opens, closes = panel({"A": wild})
    run = simulate(MANAGED, "test", opens, closes, np.full(n, 1.0), lambda d: frozenset({"A"}), {}, s,
                   closes.index[0].date())
    first_buy = run.buys[0]
    assert first_buy.value < 60_000  # well under the full ₹1,00,000 slot


def test_partial_sale_takes_the_oldest_lot_first_and_splits_its_cost(settings):
    from tradeguide.momentum import MANAGED

    s = replace(settings, momentum=replace(settings.momentum, holdings=1, exit_rank=1, lookback_days=5, skip_days=0,
                                           vol_days=20, rebalance_band_pct=1.0, capital=100_000))
    rng = np.random.default_rng(3)
    n = 120
    calm_then_wild = list(100 * np.cumprod(1 + 0.003 + np.r_[rng.normal(0, 0.003, 60), rng.normal(0, 0.05, 60)]))
    opens, closes = panel({"A": calm_then_wild})
    run = simulate(MANAGED, "test", opens, closes, np.full(n, 1.0), lambda d: frozenset({"A"}), {}, s,
                   closes.index[0].date())
    trims = [sale for sale in run.sales if sale.reason == "trimmed to its target"]
    assert trims, "volatility rose, so the holding should have been trimmed"
    first = run.buys[0]
    assert trims[0].bought == first.bought
    assert trims[0].buy_value == pytest.approx(first.value * trims[0].quantity / first.quantity, rel=1e-9)
    assert run.completed_trades == len(run.sales) - len(trims)


def test_risk_pause_sells_everything_and_buys_again_at_the_next_rebalance(settings):
    s = replace(settings, momentum=replace(settings.momentum, holdings=1, exit_rank=1, lookback_days=5, skip_days=0,
                                           pause_fall_pct=25.0, capital=100_000))
    n = 85
    path_ = list(np.linspace(100, 150, 30)) + list(np.linspace(150, 90, 10)) + list(np.linspace(90, 200, 45))
    opens, closes = panel({"A": path_})
    run = simulate(PLAIN, "test", opens, closes, np.full(n, 1.0), lambda d: frozenset({"A"}), {}, s,
                   closes.index[0].date(), pause=True)
    assert len(run.pauses) == 1
    paused_sale = next(sale for sale in run.sales if sale.reason.startswith("risk pause"))
    rebuy = next(lot for lot in run.buys if lot.bought > paused_sale.sold)
    days = [d.date() for d in closes.index]
    k = days.index(rebuy.bought)
    assert days[k - 1].month != rebuy.bought.month  # bought on a month's first trading day ...
    assert (rebuy.bought.year, rebuy.bought.month) > (paused_sale.sold.year, paused_sale.sold.month)  # ... a later month
    without = simulate(PLAIN, "test", opens, closes, np.full(n, 1.0), lambda d: frozenset({"A"}), {}, s,
                       closes.index[0].date())
    assert without.pauses == [] and not any(sale.reason.startswith("risk pause") for sale in without.sales)


# --- pass rule and the final test's safety ------------------------------------


def test_pass_rule_needs_months_trades_profit_and_a_smaller_fall_than_the_index(settings):
    from tradeguide.backtest.momentum import Run, pass_rule

    days = pd.bdate_range("2023-01-02", "2026-12-31")
    rising = pd.Series(np.linspace(500_000, 800_000, len(days)), index=days)
    sale = Sale("A", 1, date(2023, 1, 2), date(2023, 2, 1), 100, 110, Charges(0, 0, 0, 0, 0, 0, 0, 0),
                Charges(0, 0, 0, 0, 0, 0, 0, 0), "ranked 25, below 20")
    run = Run("D", "history", rising, rising * 0.7, [sale] * 60, [], 0.0, 0.0, 800_000, 500_000)
    index = pd.Series(np.r_[np.linspace(500_000, 700_000, len(days) // 2),
                            np.linspace(560_000, 650_000, len(days) - len(days) // 2)], index=days)  # falls 20%
    assert [ok for _, ok, _ in pass_rule(run, index, settings)] == [True, True, True, True]
    few = Run("D", "history", rising, rising, [sale] * 49, [], 0.0, 0.0, 800_000, 500_000)
    assert [ok for _, ok, _ in pass_rule(few, index, settings)][1] is False  # 49 completed trades
    short = rising.iloc[: 400]
    brief = Run("D", "history", short, short, [sale] * 60, [], 0.0, 0.0, 600_000, 500_000)
    assert [ok for _, ok, _ in pass_rule(brief, index, settings)][0] is False  # under 36 monthly returns


def test_coverage_gaps_list_members_without_prices():
    from tradeguide.backtest.momentum import coverage_gaps

    days = pd.bdate_range("2023-01-02", "2023-04-28")
    closes = pd.DataFrame({"A": 100.0, "B": np.nan}, index=days)
    m = Membership({"A", "B"}, [])
    assert coverage_gaps(m, closes, date(2023, 1, 1)) == {"B": 3}  # Jan, Feb, Mar month-ends


def test_final_test_refuses_to_run_twice(tmp_path, monkeypatch, capsys):
    import tradeguide.backtest.momentum as mom

    record = tmp_path / "momentum-final-test.json"
    record.write_text('{"data_through": "2026-12-23", "passed": {"momentum-D": false}}')
    monkeypatch.setattr(mom, "FINAL_RECORD", record)
    monkeypatch.setattr(mom, "load_membership", lambda *a: (_ for _ in ()).throw(AssertionError("must not load data")))
    assert mom.final_test(again=False, allow_gaps=set()) == 1
    assert "already ran" in capsys.readouterr().out
