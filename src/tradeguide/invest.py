"""Your plan: the emergency fund, the monthly SIP and the trading money cap. Fixed arithmetic only.

Your figures come from the Plan screen and are kept in data/plan.sqlite
(web/plan_store.py), never in config/, which is public. The rule numbers are
in [invest] (docs/decisions.md, 2026-12-26). The app never chooses how much
you invest: the SIP amount is yours.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime

from .settings import InvestSettings

LABELS = {
    "monthly_expenses": "monthly expenses",
    "emergency_fund": "emergency fund",
    "sip_amount": "monthly SIP amount",
    "sip_day": "SIP day",
    "index_fund_value": "index fund value",
    "trading_money": "trading money",
}
MONEY = ("monthly_expenses", "emergency_fund", "sip_amount", "index_fund_value", "trading_money")


def inr(amount: float) -> str:
    """Rupees with Indian digit grouping, as the screens show them: ₹2,40,000.00."""
    whole, paise = f"{abs(amount):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    grouped = ",".join(([head] if head else []) + groups + [tail])
    return f"{'-' if amount < 0 else ''}₹{grouped}.{paise}"


class PlanError(ValueError):
    """A figure on the Plan screen is missing or out of range. The message is shown to you."""


@dataclass(frozen=True)
class Plan:
    monthly_expenses: float
    emergency_fund: float
    sip_amount: float
    sip_day: int  # 1 to 28, so every month has it
    index_fund_value: float
    trading_money: float
    saved_at: datetime | None = None


def plan_from_form(values: dict) -> Plan:
    """The Plan screen's figures, checked. Money is in rupees and never negative."""
    missing = [LABELS[key] for key in LABELS if values.get(key) in (None, "")]
    if missing:
        raise PlanError("Fill in every figure: " + ", ".join(missing) + ".")
    try:
        money = {key: float(values[key]) for key in MONEY}
        day = float(values["sip_day"])
    except (TypeError, ValueError):
        raise PlanError("Every figure must be a number.") from None
    for key, value in money.items():
        if not math.isfinite(value) or value < 0:
            raise PlanError(f"The {LABELS[key]} cannot be negative.")
    if money["monthly_expenses"] <= 0:
        raise PlanError("Monthly expenses must be above ₹0: the emergency fund is measured in them.")
    if not day.is_integer() or not 1 <= day <= 28:
        raise PlanError("The SIP day must be a whole day from 1 to 28, so every month has it.")
    return Plan(sip_day=int(day), **{key: round(value, 2) for key, value in money.items()})


# --- emergency fund -----------------------------------------------------------


def emergency_target(plan: Plan, s: InvestSettings) -> float:
    return round(plan.monthly_expenses * s.emergency_months, 2)


def emergency_short(plan: Plan, s: InvestSettings) -> float:
    return round(max(0.0, emergency_target(plan, s) - plan.emergency_fund), 2)


def emergency_check(plan: Plan | None, s: InvestSettings) -> tuple[bool, str]:
    """Whether trading may even be considered: a plan exists and the emergency fund is full."""
    if plan is None:
        return False, "Fill in your plan first (Plan tab): the app needs to know your emergency fund before any trade."
    short = emergency_short(plan, s)
    if short > 0:
        return False, (f"Build your emergency fund first: {inr(short)} to go, to reach {s.emergency_months} months "
                       f"of expenses ({inr(emergency_target(plan, s))}).")
    return True, f"Full: {inr(plan.emergency_fund)}, at least {s.emergency_months} months of expenses."


# --- the monthly SIP -------------------------------------------------------------


def month_key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def _previous_month(key: str) -> str:
    year, month = int(key[:4]), int(key[5:])
    return f"{year - 1:04d}-12" if month == 1 else f"{year:04d}-{month - 1:02d}"


def sip_due(plan: Plan | None, recorded: set[str], today: date) -> bool:
    """Due from the SIP day until this month's installment is recorded."""
    return bool(plan and plan.sip_amount > 0 and today.day >= plan.sip_day and month_key(today) not in recorded)


def next_sip_date(plan: Plan, recorded: set[str], today: date) -> date:
    """Today if the SIP is due, else its day this month or next month."""
    if month_key(today) not in recorded:
        return today if today.day >= plan.sip_day else today.replace(day=plan.sip_day)
    year, month = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
    return date(year, month, plan.sip_day)


def sip_streak(recorded: set[str], today: date) -> int:
    """Months in a row with an installment, up to this month, or last month while this one is not done yet."""
    key = month_key(today)
    if key not in recorded:
        key = _previous_month(key)
    streak = 0
    while key in recorded:
        streak += 1
        key = _previous_month(key)
    return streak


# --- trading money ------------------------------------------------------------------


def invested_total(plan: Plan) -> float:
    """Everything invested: your index fund's value plus the money you keep for trading."""
    return round(plan.index_fund_value + plan.trading_money, 2)


def trading_cap(plan: Plan, s: InvestSettings) -> float:
    return round(invested_total(plan) * s.trading_cap_pct / 100, 2)


def cap_check(plan: Plan | None, s: InvestSettings, money_in_trades: float, new_money: float) -> tuple[bool, str]:
    """Whether money in trades, at buy prices and including a new trade, stays within the cap."""
    if plan is None:
        return False, "Fill in your plan first (Plan tab): the cap is a share of what you have invested."
    cap = trading_cap(plan, s)
    total = round(money_in_trades + new_money, 2)
    if total > cap:
        return False, (f"Money in trades would be {inr(total)}, over your cap of {inr(cap)} "
                       f"({s.trading_cap_pct:g}% of the {inr(invested_total(plan))} you have invested).")
    return True, f"{inr(total)} of your {inr(cap)} cap would be in trades."
