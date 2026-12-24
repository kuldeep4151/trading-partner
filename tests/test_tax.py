from datetime import date

import pytest

from tradeguide.backtest.costs import Charges
from tradeguide.backtest.tax import financial_year, tax_by_year, taxable_gain, trades_tax

from test_portfolio import trade


def test_financial_year_runs_april_to_march():
    assert financial_year(date(2022, 3, 31)) == 2021
    assert financial_year(date(2022, 4, 1)) == 2022


def test_short_term_gain_is_taxed_at_20pct_plus_cess(settings):
    [year] = tax_by_year({2022: (10_000.0, 0.0)}, settings.tax)
    assert year.tax == pytest.approx(10_000 * 0.20 * 1.04)


def test_long_term_gain_is_taxed_only_above_the_exemption(settings):
    [year] = tax_by_year({2022: (0.0, 200_000.0)}, settings.tax)
    assert year.tax == pytest.approx(75_000 * 0.125 * 1.04)


def test_a_loss_carries_forward_and_reduces_later_gains(settings):
    years = tax_by_year({2020: (-6_000.0, 0.0), 2021: (10_000.0, 0.0)}, settings.tax)
    assert [y.tax for y in years] == [0, pytest.approx(4_000 * 0.20 * 1.04)]


def test_a_short_term_loss_can_reduce_long_term_gains(settings):
    [year] = tax_by_year({2022: (-50_000.0, 200_000.0)}, settings.tax)
    assert year.long_term == 150_000
    assert year.tax == pytest.approx(25_000 * 0.125 * 1.04)


def test_a_long_term_loss_cannot_reduce_short_term_gains(settings):
    [year] = tax_by_year({2022: (10_000.0, -5_000.0)}, settings.tax)
    assert year.tax == pytest.approx(10_000 * 0.20 * 1.04)


def test_losses_expire_after_8_years(settings):
    years = tax_by_year({2010: (-6_000.0, 0.0), 2019: (10_000.0, 0.0)}, settings.tax)
    assert years[-1].tax == pytest.approx(10_000 * 0.20 * 1.04)


def test_stt_is_added_back_because_it_cannot_be_deducted():
    t = trade("AAA", "2026-03-02", "2026-03-05", net=100)
    with_stt = t.__class__(**{**t.__dict__, "charges": Charges(0, 30, 0, 0, 0, 0, 0, 0)})
    assert taxable_gain(with_stt) == pytest.approx(with_stt.net_pnl + 30)


def test_losing_trades_pay_no_tax(settings):
    trades = [trade("AAA", "2026-03-02", "2026-03-05", net=-300), trade("BBB", "2026-03-06", "2026-03-09", net=200)]
    assert trades_tax(trades, settings.tax) == 0
