"""Charges and slippage for an NSE delivery trade at Angel One.

Rates come from config/settings.toml [costs]. Exchanges round some charges to
the rupee; that rounding is not copied here, so totals can differ by a rupee.
"""

from __future__ import annotations

from dataclasses import dataclass, fields

from ..risk import round_to_tick
from ..settings import CostSettings


@dataclass(frozen=True)
class Charges:
    brokerage: float
    stt: float
    exchange: float
    sebi: float
    ipft: float
    stamp_duty: float
    dp: float
    gst: float

    @property
    def total(self) -> float:
        return round(sum(getattr(self, f.name) for f in fields(self)), 2)


def brokerage(value: float, c: CostSettings) -> float:
    """Lower of the percentage or the maximum, and at least the minimum, per executed order."""
    return max(c.brokerage_min, min(c.brokerage_max, value * c.brokerage_pct / 100))


def round_trip_charges(buy_value: float, sell_value: float, c: CostSettings) -> Charges:
    turnover = buy_value + sell_value
    broker = brokerage(buy_value, c) + brokerage(sell_value, c)
    exchange = turnover * c.exchange_pct / 100
    sebi = turnover * c.sebi_per_crore / 1e7
    ipft = turnover * c.ipft_pct / 100
    dp = c.dp_charge_per_sell
    gst = (broker + exchange + sebi + ipft + dp) * c.gst_pct / 100
    return Charges(
        brokerage=round(broker, 2),
        stt=round(turnover * c.stt_pct / 100, 2),
        exchange=round(exchange, 2),
        sebi=round(sebi, 2),
        ipft=round(ipft, 2),
        stamp_duty=round(buy_value * c.stamp_duty_buy_pct / 100, 2),
        dp=round(dp, 2),
        gst=round(gst, 2),
    )


def buy_fill(price: float, c: CostSettings, tick: float) -> float:
    """The price actually paid: slippage above `price`, rounded up to the tick."""
    return round_to_tick(price * (1 + c.slippage_pct / 100), tick, "up")


def sell_fill(price: float, c: CostSettings, tick: float) -> float:
    """The price actually received: slippage below `price`, rounded down to the tick."""
    return round_to_tick(price * (1 - c.slippage_pct / 100), tick, "down")


def one_side_charges(value: float, buy: bool, c: CostSettings) -> Charges:
    """Charges on a single buy or sell, for trades whose two sides happen at different times.

    The same rates as round_trip_charges: stamp duty on a buy only, the DP charge on a sell only.
    """
    broker = brokerage(value, c)
    exchange = value * c.exchange_pct / 100
    sebi = value * c.sebi_per_crore / 1e7
    ipft = value * c.ipft_pct / 100
    dp = 0.0 if buy else c.dp_charge_per_sell
    gst = (broker + exchange + sebi + ipft + dp) * c.gst_pct / 100
    return Charges(
        brokerage=round(broker, 2),
        stt=round(value * c.stt_pct / 100, 2),
        exchange=round(exchange, 2),
        sebi=round(sebi, 2),
        ipft=round(ipft, 2),
        stamp_duty=round(value * c.stamp_duty_buy_pct / 100, 2) if buy else 0.0,
        dp=round(dp, 2),
        gst=round(gst, 2),
    )
