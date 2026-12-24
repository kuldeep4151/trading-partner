"""Position size, target and loss limits. Fixed arithmetic only.

Prices are rounded to the share's tick size. Price and money arithmetic goes
through Decimal so float noise can never change a share count.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Iterable

from .settings import RiskSettings

_ROUNDING = {"down": ROUND_FLOOR, "up": ROUND_CEILING, "nearest": ROUND_HALF_UP}


def _dec(value: float | Decimal) -> Decimal:
    # Rounding to 6 places first drops float noise such as 502.00000000000006.
    return Decimal(repr(round(float(value), 6)))


def rupees(amount: float | Decimal) -> str:
    return f"-₹{-amount:,.2f}" if amount < 0 else f"₹{amount:,.2f}"


def round_to_tick(price: float, tick: float, direction: str = "nearest") -> float:
    """Round a price to a multiple of the tick size: "down", "up" or "nearest"."""
    steps = (_dec(price) / _dec(tick)).quantize(Decimal(1), rounding=_ROUNDING[direction])
    return float(steps * _dec(tick))


def highest_buy_price(trigger: float, max_above_trigger_pct: float, tick: float) -> float:
    """The most the rules allow paying: trigger plus the allowed percentage, rounded down."""
    return round_to_tick(trigger * (1 + max_above_trigger_pct / 100), tick, "down")


def shares_for_risk(risk_budget: float, buy_price: float, stop: float) -> int:
    """Whole shares whose loss from buy_price down to stop fits in risk_budget.

    This is the spec's ₹500 ÷ (entry − stop), rounded down: 520 and 512 give 62.
    Returns 0 when the stop is not below the buy price.
    """
    per_share = _dec(buy_price) - _dec(stop)
    if per_share <= 0:
        return 0
    return int((_dec(risk_budget) / per_share).to_integral_value(rounding=ROUND_FLOOR))


@dataclass(frozen=True)
class Sizing:
    quantity: int
    by_risk: int  # shares the risk budget alone would allow
    planned_loss: float  # loss at the stop if bought at the highest allowed price, before charges

    @property
    def capped_by_money(self) -> bool:
        return self.quantity < self.by_risk


def size_position(max_buy: float, stop: float, risk: RiskSettings) -> Sizing:
    """Size a trade from the highest allowed buy price.

    Using the highest allowed price rather than the trigger keeps the loss at the
    stop within the risk budget whatever the fill (correction to the spec,
    2026-12-23). The money-per-trade limit can only reduce the quantity.
    """
    by_risk = shares_for_risk(risk.risk_per_trade, max_buy, stop)
    by_money = int((_dec(risk.money_per_trade) / _dec(max_buy)).to_integral_value(rounding=ROUND_FLOOR))
    quantity = min(by_risk, by_money)
    planned_loss = float(quantity * (_dec(max_buy) - _dec(stop))) if quantity else 0.0
    return Sizing(quantity, by_risk, planned_loss)


def target_price(fill: float, stop: float, multiple: float, tick: float) -> float:
    """fill + multiple × (fill − stop), from the actual fill price.

    Rounded up so the reward is never less than `multiple` times the risk.
    """
    risk = _dec(fill) - _dec(stop)
    return round_to_tick(float(_dec(fill) + _dec(multiple) * risk), tick, "up")


def open_risk(quantity: int, fill: float, stop: float) -> float:
    """What an open trade loses if it is sold at its stop, before charges."""
    return max(0.0, float(quantity * (_dec(fill) - _dec(stop))))


@dataclass(frozen=True)
class LimitCheck:
    allowed: bool
    reason: str


def is_paused(cumulative_loss: float, risk: RiskSettings) -> bool:
    """True once cumulative losses reach the total stop. Stays paused until reviewed."""
    return _dec(cumulative_loss) >= _dec(risk.total_loss_stop)


def check_new_trade(
    new_trade_risk: float,
    losses_today: float,
    open_risks: Iterable[float],
    cumulative_loss: float,
    risk: RiskSettings,
) -> LimitCheck:
    """Whether a new trade fits the total stop and the daily limit.

    The daily limit counts today's losses, the risk on every open trade and the
    new trade's own planned loss. A trade over the limit is blocked, not shrunk.
    """
    if is_paused(cumulative_loss, risk):
        return LimitCheck(
            False,
            f"Paused: total losses of {rupees(cumulative_loss)} reached the {rupees(risk.total_loss_stop)} stop. "
            "Review your trades before trading again.",
        )
    used = _dec(losses_today) + sum((_dec(r) for r in open_risks), Decimal(0))
    total = used + _dec(new_trade_risk)
    limit = _dec(risk.daily_loss_limit)
    if total > limit:
        return LimitCheck(
            False,
            f"Over the daily limit: today's losses and open risk come to {rupees(used)}, and this trade "
            f"adds {rupees(new_trade_risk)}, which is more than {rupees(limit)}.",
        )
    return LimitCheck(True, f"Within limits: {rupees(total)} of the {rupees(limit)} daily limit would be in use.")
