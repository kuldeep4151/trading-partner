from dataclasses import replace
from datetime import date

import pandas as pd
import pytest

from tradeguide.backtest.metrics import index_hold, summarize
from tradeguide.backtest.report import SURVIVORSHIP, render
from tradeguide.backtest.run import pass_checks, run_backtest
from tradeguide.candles import load_csv
from tradeguide.data.adjust import Adjustment
from tradeguide.data.history import Series
from tradeguide.settings import PROJECT_ROOT

from test_portfolio import trade

SAMPLE = sorted((PROJECT_ROOT / "sample_data").glob("*.csv"))


def sample_series(adjustments=()):
    return {p.stem: Series(p.stem, load_csv(p), 0.05, tuple(adjustments)) for p in SAMPLE}


def test_report_is_repeatable(settings):
    texts = [
        render(run_backtest(sample_series(), settings, date(2025, 3, 1), None, None, "Sample data"), settings, sample=True)
        for _ in range(2)
    ]
    assert texts[0] == texts[1]
    assert "Breakout: would" in texts[0] and "Hammer: would" in texts[0]


def test_development_run_never_reads_the_untouched_period(settings):
    """Replacing every candle from the cut-off on with nonsense changes nothing."""
    cut = date(2026, 6, 1)
    changed = {}
    for name, s in sample_series().items():
        candles = s.candles.copy()
        later = candles["date"] >= pd.Timestamp(cut)
        candles.loc[later, ["open", "high", "low", "close"]] *= 3.0
        candles.loc[later, "volume"] = 1
        changed[name] = replace(s, candles=candles)
    a = run_backtest(sample_series(), settings, date(2025, 3, 1), cut, None, "dev")
    b = run_backtest(changed, settings, date(2025, 3, 1), cut, None, "dev")
    assert a.fingerprint == b.fingerprint
    assert render(a, settings, sample=True) == render(b, settings, sample=True)


def adjusted_for(candles, factor):
    """Candles as adjust_candles leaves them after a split dated later: prices × factor, volume ÷ factor."""
    prices = {c: candles[c] * factor for c in ("open", "high", "low", "close")}
    return candles.assign(**prices, volume=candles["volume"] / factor)


def test_development_run_undoes_splits_dated_after_it(settings):
    """A split in the untouched period must not rescale development prices."""
    split = Adjustment("DEMOA", date(2026, 9, 1), 0.5, "file", "test split")
    plain = sample_series()
    halved = {
        n: replace(s, candles=adjusted_for(s.candles, 0.5), adjustments=(split,)) if n == "DEMOA" else s
        for n, s in plain.items()
    }
    a = run_backtest(plain, settings, date(2025, 3, 1), date(2026, 6, 1), None, "dev")
    b = run_backtest(halved, settings, date(2025, 3, 1), date(2026, 6, 1), None, "dev")
    assert a.fingerprint == b.fingerprint


def test_report_warns_about_survivorship_bias_on_real_data(settings):
    result = run_backtest(sample_series(), settings, date(2025, 3, 1), None, None, "Development period")
    assert SURVIVORSHIP in render(result, settings, sample=False)


def test_worst_fall_must_stay_within_1pct_of_the_money_in_trades(settings):
    winners = [trade(f"S{i:03}", "2026-03-02", "2026-03-03", net=50) for i in range(150)]
    assert all(c.passed for c in pass_checks(summarize(winners), 40_000, settings))
    one_loss = winners + [trade("LOSS", "2026-03-04", "2026-03-05", net=-500)]
    checks = pass_checks(summarize(one_loss), 40_000, settings)
    assert [c.passed for c in checks] == [True, True, False]  # ₹500 fall > 1% of ₹40,000 (₹400)
    assert all(c.passed for c in pass_checks(summarize(one_loss), 60_000, settings))  # ₹600 allowed


def test_worst_fall_can_be_judged_against_the_index_fund(settings):
    vs_index = replace(settings, backtest=replace(settings.backtest, max_drawdown_vs_index=True))
    winners = [trade(f"S{i:03}", "2026-03-02", "2026-03-03", net=50) for i in range(150)]
    losses = winners + [trade(f"L{i}", "2026-03-04", "2026-03-05", net=-1000) for i in range(5)]
    s = summarize(losses)  # falls ₹5,000 from its peak
    assert [c.passed for c in pass_checks(s, 20_000, vs_index, index_fall_pct=38.5)] == [True, True, True]  # 25%
    assert not pass_checks(s, 10_000, vs_index, index_fall_pct=38.5)[2].passed  # 50% is worse than 38.5%
    assert not pass_checks(s, 20_000, vs_index, index_fall_pct=None)[2].passed


def test_summary_worst_fall_and_losing_streak():
    days = [("2026-03-02", "2026-03-03", 300), ("2026-03-03", "2026-03-04", -200), ("2026-03-04", "2026-03-05", -250),
            ("2026-03-05", "2026-03-06", 100), ("2026-03-06", "2026-03-09", -400)]
    s = summarize([trade(f"S{i}", a, b, net=n) for i, (a, b, n) in enumerate(days)])
    assert s.net == -450
    assert s.max_drawdown == 750  # from +300 down to −450
    assert s.longest_losing_streak == 2
    assert s.profit_factor == round(400 / 850, 2)


def test_index_buy_and_hold():
    dates = pd.bdate_range("2025-12-30", periods=4)
    index = pd.DataFrame({"date": dates, "open": [100, 110, 90, 95], "close": [110, 90, 95, 120]})
    hold = index_hold(index, date(2025, 12, 30), None)
    assert hold.return_pct == pytest.approx(20.0)
    assert hold.max_drawdown_pct == round((110 - 90) / 110 * 100, 1)
    assert hold.yearly_change_pct == {2025: -10.0, 2026: 33.3}
