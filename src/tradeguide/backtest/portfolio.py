"""Apply the loss limits to simulated trades, in date order.

Each trade's path depends only on prices, so the trades are simulated first and
then taken or skipped here as the limits allow (docs/decisions.md, stage 2):

- Each day, trades that exit that day are closed first; their losses count as
  today's losses. Then that day's new buys are checked one at a time, in order
  of signal date and then symbol, with the engine's check_new_trade.
- One open trade per share. A second buy of a share already held is skipped.
- When net losses since the last review reach the total stop, trading pauses
  for the rest of that day. The backtest then treats the pause as reviewed and
  carries on, and the report lists every pause.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..risk import check_new_trade, is_paused, open_risk
from ..settings import RiskSettings
from .simulate import Trade

DAILY_LIMIT = "daily limit"
ALREADY_HELD = "already holding the share"
PAUSED = "paused by the total stop"


@dataclass(frozen=True)
class Skipped:
    trade: Trade
    reason: str


@dataclass(frozen=True)
class PortfolioResult:
    taken: tuple[Trade, ...]
    skipped: tuple[Skipped, ...]
    pauses: tuple[date, ...]
    peak_capital: float  # most money in open trades at once


def run_portfolio(trades: list[Trade], risk: RiskSettings) -> PortfolioResult:
    candidates = sorted(trades, key=lambda t: (t.entry_date, t.signal_date, t.symbol, t.pattern))
    days = sorted({t.entry_date for t in candidates} | {t.exit_date for t in candidates})
    by_entry: dict = {}
    for t in candidates:
        by_entry.setdefault(t.entry_date, []).append(t)

    open_trades: list[Trade] = []
    taken: list[Trade] = []
    skipped: list[Skipped] = []
    pauses: list[date] = []
    cumulative = 0.0
    reviewed_at = 0.0  # cumulative P&L when trading last resumed
    peak_capital = 0.0

    for day in days:
        losses_today = 0.0
        paused_today = False

        def close(trade: Trade) -> None:
            nonlocal cumulative, reviewed_at, losses_today, paused_today
            open_trades.remove(trade)
            cumulative += trade.net_pnl
            losses_today += max(0.0, -trade.net_pnl)
            if not paused_today and is_paused(max(0.0, reviewed_at - cumulative), risk):
                pauses.append(day.date())
                paused_today = True
                reviewed_at = cumulative

        for trade in [t for t in open_trades if t.exit_date == day]:
            close(trade)
        for trade in by_entry.get(day, []):
            if paused_today:
                skipped.append(Skipped(trade, PAUSED))
                continue
            if any(t.symbol == trade.symbol for t in open_trades):
                skipped.append(Skipped(trade, ALREADY_HELD))
                continue
            check = check_new_trade(
                trade.planned_loss,
                losses_today,
                [open_risk(t.quantity, t.entry_price, t.stop) for t in open_trades],
                max(0.0, reviewed_at - cumulative),
                risk,
            )
            if not check.allowed:
                skipped.append(Skipped(trade, DAILY_LIMIT))
                continue
            open_trades.append(trade)
            taken.append(trade)
            peak_capital = max(peak_capital, sum(t.buy_value for t in open_trades))
            if trade.exit_date == day:
                close(trade)

    return PortfolioResult(tuple(taken), tuple(skipped), tuple(pauses), round(peak_capital, 2))
