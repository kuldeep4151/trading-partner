"""Fixed text templates for every instruction. Numbers come from the engine; nothing is generated."""

from __future__ import annotations

from ..patterns import Signal
from ..risk import rupees

PATTERN_NAMES = {"breakout": "Breakout", "hammer": "Hammer at support"}


def buy(signal: Signal, quantity: int, target: float) -> dict:
    return {
        "title": f"Buy {quantity} {signal.symbol}",
        "steps": [
            f"Place a limit buy order for {quantity} shares of {signal.symbol} at {rupees(signal.max_buy)}, "
            "the highest price the rules allow.",
            f"As soon as it fills, place the stop-loss at {rupees(signal.stop)} at once "
            "(a GTT order if Angel One offers it for this share).",
            f"Target {rupees(target)}. If neither is reached, sell after the time limit.",
            "Skipping is allowed. Never buy above the limit price.",
        ],
    }


def buy_why(signal: Signal) -> list[str]:
    lines = [f"{PATTERN_NAMES.get(signal.pattern, signal.pattern)} on {signal.signal_date.date()}."]
    lines += [f"{c.name}: {c.detail}" for c in signal.checks]
    lines.append(f"Wrong if: {signal.disproved_if}")
    lines.append(f"Planned loss at the stop: {rupees(signal.planned_loss)} before charges.")
    return lines


def sell(symbol: str, quantity: int) -> dict:
    return {
        "title": f"Sell {quantity} {symbol}",
        "steps": [
            "First cancel the stop-loss or GTT order for this share in Angel One.",
            f"Then sell all {quantity} shares.",
            "Tell the app the price you sold at.",
        ],
    }


SELL_REASONS = {
    "stop": "The price reached the stop-loss at {stop}. The setup failed; selling limits the loss.",
    "target": "The price reached the target at {target}.",
    "time": "The time limit is up: {days} trading days since you bought.",
}


def sell_why(reason: str, **values) -> list[str]:
    return [SELL_REASONS[reason].format(**values)]


WAIT = {
    "title": "Wait. Don't trade.",
    "steps": ["Prices have not updated, so the screens cannot be trusted right now. Buy signals are hidden."],
}


def wait_why(seconds: float | None) -> list[str]:
    if seconds is None:
        return ["No live price has arrived yet. Live prices start in stage 4."]
    return [f"The last price update was {seconds:.0f} seconds ago (more than 60, in market hours)."]


HOLDINGS = {
    "title": "Check your holdings first",
    "steps": [
        "The app's holdings differ from Angel One's. Advice could be wrong until they match.",
        "If Angel One is right, record the missing buy or sell in the journal, then come back.",
    ],
}


NOTHING = {"title": "Nothing to do now", "steps": ["No buy or sell is due. The stocks below are being watched."]}

NOT_PASSED = (
    "No rule has passed its final test yet, so no buy signals are shown. This is a normal result. "
    "In every test so far, holding a Nifty 50 index fund did better after costs and tax (docs/decisions.md)."
)
PLACEHOLDER = "Money per trade is still a placeholder. Set the real amount before any real trade."
HOLDINGS_NOT_READ = "Holdings are not read from Angel One yet (stage 4). Check them yourself before acting."
SAMPLE_NOTICE = "SAMPLE DATA. The rules have not passed their tests: these signals are for trying the screens only."
UPCOMING_NOTE = "Trigger prices of setups being watched. These are not predictions."


def sip(amount: str) -> dict:
    return {
        "title": f"Invest {amount} in your index fund",
        "steps": [
            f"Put {amount} into your Nifty 50 index fund, in the app you invest with.",
            "Then press “I invested it”. If you put in a different amount, change it before saving.",
        ],
    }


def sip_why(amount: str, day: int) -> list[str]:
    return [
        f"Your plan: {amount} on day {day} of each month.",
        "Investing every month, whatever the market is doing, is the part of this app with evidence behind it. In "
        "every test so far, a Nifty 50 index fund did better than the trading rules after costs and tax.",
        "This is not a prediction. Index funds fall when the market falls; the plan works over years, not months.",
    ]


FUND_POINTS = (
    "It tracks the Nifty 50 index.",
    "It is a direct plan, not a regular plan, so no distributor commission comes out of your returns.",
    "Its expense ratio (the yearly fee) is low. The app's comparisons assume {fee}% a year.",
    "Its tracking error is low: it follows the index closely.",
    "The app names no fund. Compare them on these points in the app you invest with.",
)
PLAN_PRIVACY = ("Your figures stay on this computer, in data/plan.sqlite, never in the project's files. Delete them "
                "with: python -m tradeguide.data delete --plan")
