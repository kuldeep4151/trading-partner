"""The monthly review: what you did against what the rules said, after charges, beside the index fund.

Worked out from the journal and your plan's records; nothing new is stored.
Fixed text only, and no score (docs/decisions.md, 2026-12-26).
"""

from __future__ import annotations

import re
from datetime import date, datetime

import numpy as np
import pandas as pd

from .guard import SOURCES
from .invest import Plan, inr, month_key, sip_streak

PATTERNS = {"breakout": "Breakout", "hammer": "Hammer at support"}
MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
EXITS = ("Stop-loss", "Target", "Time limit", "Sold early, by hand")
DONT_TRADE = "Don't trade"


def month_label(month: str) -> str:
    return datetime.strptime(month, "%Y-%m").strftime("%B %Y")


def trade_source(signal_id: str) -> str:
    """Where a trade came from: an app signal's pattern, the source chosen on Check a trade, or "Other"."""
    parts = signal_id.split("|")
    if parts[0] in SOURCES:
        return SOURCES[parts[0]]
    if len(parts) == 3 and parts[1] in PATTERNS:
        return f"App signal ({PATTERNS[parts[1]]})"
    return "Other"


def exit_label(reason: str | None, days_held: int, max_days: int) -> str:
    if reason == "stop":
        return "Stop-loss"
    if reason == "target":
        return "Target"
    return "Time limit" if days_held >= max_days else "Sold early, by hand"


def _day(iso: str) -> date:
    return datetime.fromisoformat(iso).date()


def index_move(closes: pd.Series | None, money: float, bought: date, sold: date) -> float | None:
    """The Nifty 50's move on `money` from the buy day's close to the sale day's close, or None if not stored."""
    if closes is None or closes.empty or pd.Timestamp(sold) > closes.index[-1]:
        return None
    before_buy = closes.loc[: pd.Timestamp(bought)]
    before_sale = closes.loc[: pd.Timestamp(sold)]
    if before_buy.empty:
        return None
    return round(money * (float(before_sale.iloc[-1]) / float(before_buy.iloc[-1]) - 1), 2)


def months_with_activity(today: date, trades: list[dict], signals: list[dict], checks: list[dict],
                         reviews: list[dict], sips: list[dict]) -> list[str]:
    """This month and every month with something in it, newest first."""
    found = {month_key(today)}
    found |= {t["sold_at"][:7] for t in trades if t.get("sold_at")} | {t["bought_at"][:7] for t in trades}
    found |= {s["signal_date"][:7] for s in signals} | {c["at"][:7] for c in checks}
    found |= {r["at"][:7] for r in reviews} | {s["month"] for s in sips}
    return sorted(found, reverse=True)


def monthly(month: str, today: date, trades: list[dict], signals: list[dict], checks: list[dict], reviews: list[dict],
            sips: list[dict], plan: Plan | None, closes: pd.Series | None, max_holding_days: int) -> dict:
    """Everything the review shows for one month. `trades` are all trades, open and closed."""
    closed = []
    for t in sorted((t for t in trades if t.get("sold_at") and t["sold_at"][:7] == month), key=lambda t: t["sold_at"]):
        bought, sold = _day(t["bought_at"]), _day(t["sold_at"])
        days = int(np.busday_count(bought, sold))
        money = t["quantity"] * t["buy_price"]
        gross = round(t["quantity"] * (t["sold_price"] - t["buy_price"]), 2)
        closed.append({
            "symbol": t["symbol"], "source": trade_source(t["signal_id"]), "bought": bought.isoformat(),
            "sold": sold.isoformat(), "days": days, "quantity": t["quantity"], "buy_price": t["buy_price"],
            "sold_price": t["sold_price"], "exit": exit_label(t["reason"], days, max_holding_days),
            "net": round(t["net"], 2), "charges": round(gross - t["net"], 2), "gross": gross,
            "index_move": index_move(closes, money, bought, sold),
        })
    moves = [c["index_move"] for c in closed if c["index_move"] is not None]
    totals = {
        "count": len(closed), "wins": sum(c["net"] > 0 for c in closed), "losses": sum(c["net"] < 0 for c in closed),
        "net": round(sum(c["net"] for c in closed), 2), "gross": round(sum(c["gross"] for c in closed), 2),
        "charges": round(sum(c["charges"] for c in closed), 2),
        "index_move": round(sum(moves), 2) if moves else None, "index_covered": len(moves),
    }

    statuses = [s["status"] for s in signals if s["signal_date"][:7] == month]
    month_checks = [c for c in checks if c["at"][:7] == month]
    verdicts = {"dont": sum(c["verdict"] == DONT_TRADE for c in month_checks),
                "within": sum(c["verdict"].startswith("Within") for c in month_checks),
                "matches": sum(c["verdict"].startswith("Matches") for c in month_checks)}
    after_dont = []
    for t in trades:
        if t["bought_at"][:7] != month or t["signal_id"].split("|")[0] not in SOURCES:
            continue
        before = [c for c in checks if c["at"] <= t["bought_at"] and c["symbol"] == t["symbol"]
                  and c["buy_price"] == t["buy_price"] and c["stop"] == t["stop"] and c["quantity"] == t["quantity"]]
        if before and max(before, key=lambda c: c["at"])["verdict"] == DONT_TRADE:
            after_dont.append({"symbol": t["symbol"], "bought": _day(t["bought_at"]).isoformat(),
                               "quantity": t["quantity"], "buy_price": t["buy_price"]})

    recorded = next((s for s in sips if s["month"] == month), None)
    months = {s["month"] for s in sips}
    month_end = min(today, (pd.Timestamp(month + "-01") + pd.offsets.MonthEnd(0)).date())
    sip = {"planned": plan.sip_amount if plan else None, "day": plan.sip_day if plan else None,
           "recorded": recorded["amount"] if recorded else None, "streak": sip_streak(months, month_end)}
    month_reviews = [r for r in reviews if r["at"][:7] == month]
    exits = {name: sum(c["exit"] == name for c in closed) for name in EXITS}
    out = {
        "month": month, "label": month_label(month), "to_date": month == month_key(today),
        "sip": sip, "trades": closed, "totals": totals,
        "signals": {status: statuses.count(status) for status in ("shown", "bought", "skipped", "expired", "cancelled")},
        "checks": {"total": len(month_checks), **verdicts}, "after_dont": after_dont, "exits": exits,
        "reviews": month_reviews, "index_available": closes is not None and not closes.empty,
    }
    out["notes"] = notes(out, plan, today)
    return out


def notes(r: dict, plan: Plan | None, today: date) -> list[dict]:
    """A few plain sentences from the month's numbers. Tone: good, info or warn."""
    out = []
    sip, t = r["sip"], r["totals"]
    if plan is None:
        out.append(("info", "Fill in your plan to follow your SIP here."))
    elif sip["recorded"] is not None:
        out.append(("good", f"You invested {inr(sip['recorded'])} in your index fund in {r['label']}."))
    elif plan.sip_amount > 0 and r["to_date"] and today.day < plan.sip_day:
        out.append(("info", f"Your SIP of {inr(plan.sip_amount)} is due on day {plan.sip_day}."))
    elif plan.sip_amount > 0:
        out.append(("warn", f"No SIP was recorded for {r['label']}."))
    if not t["count"]:
        out.append(("info", "No trades closed this month."))
    else:
        trades = f"{t['count']} closed {'trade' if t['count'] == 1 else 'trades'}"
        if t["net"] >= 0:
            out.append(("good", f"Your {trades} made {inr(t['net'])} after charges."))
        else:
            out.append(("warn", f"Your {trades} lost {inr(-t['net'])} after charges."))
        if t["index_move"] is not None:
            word = "gained" if t["index_move"] >= 0 else "lost"
            scope = "" if t["index_covered"] == t["count"] else f" (for the {t['index_covered']} trades the stored prices reach)"
            out.append(("info", f"On the same money over the same days, the Nifty 50 {word} {inr(abs(t['index_move']))}"
                                f"{scope}, before fund costs."))
        if t["charges"] > 0 and t["gross"] > 0:
            out.append(("info", f"Charges took {inr(t['charges'])}: {t['charges'] / t['gross'] * 100:.0f}% of what "
                                "your trades made before charges."))
        elif t["charges"] > 0:
            out.append(("info", f"Charges added {inr(t['charges'])} to the losses."))
        early = r["exits"]["Sold early, by hand"]
        if early:
            out.append(("info", f"{early} {'trade was' if early == 1 else 'trades were'} sold by hand before the stop, "
                                "target or time limit."))
    if r["after_dont"]:
        n = len(r["after_dont"])
        out.append(("warn", f"{n} {'trade was' if n == 1 else 'trades were'} placed after a “Don't trade” verdict."))
    if r["reviews"]:
        n = len(r["reviews"])
        out.append(("info", f"You wrote {n} {'review' if n == 1 else 'reviews'} of your losses."))
    return [{"tone": tone, "text": text} for tone, text in out]
