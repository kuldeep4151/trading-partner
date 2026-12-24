"""Capital gains tax for a resident individual, year by year (April to March).

Rates come from config/settings.toml [tax]. The rules modelled:

- Gains on shares held 12 months or less are short-term; longer is long-term.
- Brokerage, exchange fees, stamp duty, GST and DP charges reduce the gain.
  STT does not: the law does not allow it as a deduction.
- A short-term loss can reduce short-term or long-term gains; a long-term loss
  only long-term gains. Unused losses carry forward for 8 years, assuming every
  return is filed on time.
- Long-term gains above the yearly exemption are taxed; cess is added to the tax.

Surcharge, the basic exemption limit and other income are not modelled.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..settings import TaxSettings
from .simulate import Trade


def financial_year(day: date) -> int:
    """The year a financial year starts in: 15 March 2022 is in 2021 (2021-22)."""
    return day.year if day.month >= 4 else day.year - 1


def taxable_gain(trade: Trade) -> float:
    """Net profit with STT added back, because STT cannot be deducted."""
    return trade.net_pnl + trade.charges.stt


@dataclass(frozen=True)
class YearTax:
    year: int
    short_term: float
    long_term: float
    tax: float


def tax_by_year(gains: dict[int, tuple[float, float]], t: TaxSettings) -> list[YearTax]:
    """Tax for each financial year from {year: (short-term gain, long-term gain)}."""
    carried_short: list[list] = []  # [year, amount] of unused short-term losses, oldest first
    carried_long: list[list] = []
    result = []
    for year in sorted(gains):
        short, long_ = gains[year]
        for pool in (carried_short, carried_long):
            pool[:] = [loss for loss in pool if year - loss[0] <= t.loss_carry_years]
        if short < 0 and long_ > 0:
            used = min(-short, long_)
            short, long_ = short + used, long_ - used
        if short < 0:
            carried_short.append([year, -short])
            short = 0.0
        if long_ < 0:
            carried_long.append([year, -long_])
            long_ = 0.0
        short = _use(carried_short, short)
        long_ = _use(carried_short, long_)
        long_ = _use(carried_long, long_)
        long_taxable = max(0.0, long_ - t.ltcg_exemption)
        tax = (short * t.stcg_pct + long_taxable * t.ltcg_pct) / 100 * (1 + t.cess_pct / 100)
        result.append(YearTax(year, round(short, 2), round(long_, 2), round(tax, 2)))
    return result


def trades_tax(trades: list[Trade], t: TaxSettings) -> float:
    """Total tax on a set of swing trades, all short-term, taxed in the year each was sold."""
    gains: dict[int, tuple[float, float]] = {}
    for trade in trades:
        year = financial_year(trade.exit_date.date())
        short, long_ = gains.get(year, (0.0, 0.0))
        gains[year] = (short + taxable_gain(trade), long_)
    return round(sum(y.tax for y in tax_by_year(gains, t)), 2)


def _use(pool: list[list], gain: float) -> float:
    for loss in pool:
        if gain <= 0:
            break
        used = min(loss[1], gain)
        loss[1] -= used
        gain -= used
    pool[:] = [loss for loss in pool if loss[1] > 0]
    return gain
