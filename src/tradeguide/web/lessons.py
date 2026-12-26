"""Short lessons in plain words, linked from the screens (docs/decisions.md, 2026-12-26).

Fixed text only. Every figure comes from this project's own records
(docs/decisions.md, the README) or a linked source. Lessons explain; they never
recommend a trade.
"""

from __future__ import annotations

from dataclasses import dataclass

SEBI_FNO = ("https://www.sebi.gov.in/media-and-notifications/press-releases/sep-2024/updated-sebi-study-reveals-93-of-"
            "individual-traders-incurred-losses-in-equity-fando-between-fy22-and-fy24-aggregate-losses-exceed-1-8-"
            "lakh-crores-over-three-years_86906.html")
SEBI_INTRADAY = ("https://www.sebi.gov.in/media-and-notifications/press-releases/jul-2024/sebi-study-finds-that-7-out-"
                 "of-10-individual-intraday-traders-in-equity-cash-segment-make-losses_84948.html")


@dataclass(frozen=True)
class Lesson:
    slug: str
    title: str
    summary: str
    body: tuple[str, ...]
    in_app: tuple[str, ...]
    sources: tuple[tuple[str, str], ...] = ()


LESSONS = (
    Lesson(
        "nothing-to-do", "Why the app usually says “Nothing to do”",
        "Most days the right move is no move. That is the app working, not failing.",
        (
            "A trading rule earns a place on the Today screen only after it makes money, after all costs, on years of "
            "prices it was never adjusted on. So far no rule here has passed.",
            "The swing rules lost money after charges over 2012–2022. Momentum D failed its one final test over "
            "2023–2026: its worst fall was 18.1% against the index fund's 15.8%, and after tax it ended with "
            "₹6,41,002 against the index fund's ₹6,99,331.",
            "Until a rule passes, the app's answer is to invest every month in a Nifty 50 index fund and leave "
            "trading alone.",
        ),
        (
            "Buy signals stay hidden until a rule passes its final test.",
            "“Wait. Don't trade.” appears when prices stop updating, because advice on old prices cannot be trusted.",
        ),
    ),
    Lesson(
        "index-fund-sip", "Index funds and the monthly SIP",
        "An index fund owns all 50 Nifty companies for you. A SIP buys it every month, so you never have to guess "
        "when to buy.",
        (
            "A Nifty 50 index fund holds the 50 large companies in the index, in the index's own proportions. You pay "
            "a small yearly fee, the expense ratio; the app's comparisons assume 0.22% a year.",
            "A SIP (systematic investment plan) puts a fixed amount in on a fixed day each month. The same amount buys "
            "more units when prices are low and fewer when they are high, and you never have to decide when to buy.",
            "It is not a prediction. Index funds fall when the market falls: over 2012–2022 the Nifty 50 index fund "
            "was at its worst 38.5% below its earlier peak. The plan works over years, not months.",
        ),
        (
            "The Plan tab keeps your SIP amount and day, and the Today screen reminds you on that day.",
            "Money in trades is capped at 10% of what you have invested, so any trading stays small next to it.",
        ),
    ),
    Lesson(
        "emergency-fund", "The emergency fund comes first",
        "About six months of expenses kept safe, so you never have to sell investments, or trade, because money is "
        "short.",
        (
            "Jobs end, people fall ill and repairs come at bad times. An emergency fund is money for those moments: "
            "about six months of your normal expenses.",
            "Keep it where you can reach it within days and where its value does not swing: a savings account or "
            "fixed deposits. Not shares, and not an equity fund: those can be far down exactly when you need the "
            "money. The Nifty 50 was at its worst 38.5% below its peak during 2012–2022.",
            "Without one, a surprise bill can force you to sell at a loss, or to trade to win the money back quickly. "
            "Both tend to make things worse.",
        ),
        (
            "Every trade check fails until your emergency fund reaches 6 months of expenses.",
            "The app's own buys are blocked for the same reason.",
        ),
    ),
    Lesson(
        "risk-per-trade", "Risk per trade: the ₹500 rule",
        "Decide how much you can lose before you buy, then size the trade to fit.",
        (
            "Every trade here risks at most ₹500: the loss if the price falls to the stop-loss, before charges. The "
            "number of shares comes from that, not from how much money you have.",
            "Shares = ₹500 ÷ (buy price − stop-loss), rounded down. With a highest buy price of ₹520 and a stop at "
            "₹512, that is ₹500 ÷ ₹8 = 62 shares.",
            "Two more limits sit on top. Today's losses plus the risk on open trades may not pass ₹1,000. Everything "
            "pauses once losses since your last review reach ₹2,000.",
            "A price can jump past a stop overnight, so a loss can be bigger than planned. The limits keep that rare "
            "event small.",
        ),
        (
            "The Today screen sizes every buy this way and refuses more shares than the rule allows.",
            "Check a trade tells you the most shares a stop allows.",
        ),
    ),
    Lesson(
        "stop-loss", "The stop-loss",
        "The price at which you sell to keep a loss small. Chosen before you buy, placed as soon as you do.",
        (
            "A stop-loss is the price that proves the trade wrong. If the share falls there, you sell, take the small "
            "loss and move on.",
            "Place it in Angel One as soon as the buy fills. A trade held for days needs an order that lasts, such as "
            "a GTT (good till triggered) order, if Angel One offers one for the share.",
            "Never move a stop further away to avoid taking the loss. That turns a small, planned loss into a large, "
            "unplanned one.",
            "A stop is not a guarantee. If the price opens below it after bad news, the sale happens lower.",
        ),
        (
            "Every buy instruction gives the stop, and every sell starts by cancelling it.",
            "Check a trade fails any idea without a stop below the buy price.",
        ),
    ),
    Lesson(
        "costs", "What charges do to small trades",
        "Brokerage, STT, the DP charge and GST are paid on every trade, win or lose. On small trades they eat a large "
        "share of what you risk.",
        (
            "A delivery trade at Angel One pays STT of 0.1% on the buy and again on the sale, brokerage, stamp duty, "
            "exchange and SEBI fees, a ₹20 DP charge when you sell, and GST on several of these. Slippage, a slightly "
            "worse price than planned, comes on top.",
            "An example: 20 shares at ₹1,250 with a stop at ₹1,235 risk ₹300. The charges on that trade come to "
            "about ₹126, which is 42% of what you were risking.",
            "In the backtests, the swing rules were close to break-even before costs, and charges turned that into "
            "clear losses. Breakout lost ₹10,544 before costs and ₹56,926 after, over 558 trades.",
        ),
        (
            "Check a trade fails an idea whose charges are more than 10% of its risk.",
            "Every result in the app is after charges.",
        ),
    ),
    Lesson(
        "tested-rules", "What “tested” means here",
        "A rule counts only if it makes money on prices it has never seen, and every rule is written down before it "
        "is tested.",
        (
            "Anyone can find a rule that would have worked in the past: try enough rules and one fits by luck. So "
            "every rule here is written down and committed before it runs, and every version tried is counted. So "
            "far: 30.",
            "Rules are built on 2012–2022, the development years. Each then gets one final test on 2023 onward, years "
            "it was never adjusted on. A rule that fails is not adjusted and tested again on the same years.",
            "When no untouched years are left, the only honest test is the future: a paper test with no real money, "
            "like momentum D's from 31 December 2026.",
        ),
        (
            "The Today screen shows buys only from a rule that passed its final test. None has.",
            "docs/decisions.md and docs/research-log.md record every rule and every result.",
        ),
    ),
    Lesson(
        "tips-fno-intraday", "Tips, F&O and intraday",
        "Three of the most common ways people lose money in the market. The app keeps all three out.",
        (
            "SEBI has studied traders in India. About 93% of individual traders in equity futures and options lost "
            "money over FY22–FY24. In the cash market, 71% of individual intraday traders lost money in FY2022-23.",
            "A tip comes with no tested rule and no stop chosen for your money. When it goes wrong, nobody tells you "
            "to sell.",
            "F&O and intraday trades are fast and often borrowed against, and their costs are paid many times over. "
            "The app has no rules for them and gives no advice on them.",
        ),
        ("Check a trade fails any idea that comes from a tip, F&O or intraday.",),
        (
            ("SEBI: 93% of individual traders incurred losses in equity F&O between FY22 and FY24", SEBI_FNO),
            ("SEBI: 7 out of 10 individual intraday traders in the equity cash segment make losses", SEBI_INTRADAY),
        ),
    ),
    Lesson(
        "losing-streaks", "Losing streaks and the review",
        "After two losses in a row, new trades pause until you write down what went wrong.",
        (
            "Losses come in runs, even with a good rule. The danger is what people do next: trade bigger or faster to "
            "win the money back. That is how small losses become large ones.",
            "So after 2 losing trades in a row, or ₹2,000 of losses since your last review, new trades pause. Selling "
            "what you hold carries on as normal.",
            "To lift the pause, look at the trades in Charts and journal, then write what went wrong and what you will "
            "do differently. It works from the next trading day, so the review happens with a clear head.",
        ),
        (
            "The pause and the review button are on the Today screen.",
            "Your notes are kept in the journal and shown in the monthly review.",
        ),
    ),
    Lesson(
        "reading-the-chart", "Reading the chart",
        "Each candle is one day. The lines show where the rules see support, resistance, the entry, the stop and the "
        "target.",
        (
            "A candle shows a day's open, high, low and close. A hollow candle closed higher than it opened; a filled "
            "one closed lower.",
            "Support is a price the share has turned up from at least twice in the last 40 days; resistance is one it "
            "has turned down from at least twice. The trigger is the price a buy needs, the stop is where the trade "
            "is wrong, and the target is twice the risk above the buy.",
            "The two patterns here are a breakout (a close above resistance on high volume) and a hammer at support "
            "(a day with a long lower wick, at least twice its body, right at support). Both lost money after charges "
            "in the tests, so their signals appear only in the sample session.",
        ),
        ("Point at a day on the chart, or focus it and use the arrow keys, to read its prices.",),
    ),
    Lesson(
        "momentum-paper-test", "Momentum and the paper test",
        "A monthly rule that holds the strongest Nifty 50 shares. It failed its final test, so it is now followed "
        "with paper money only.",
        (
            "Momentum D ranks the Nifty 50 each month by their return over the past year, leaving out the latest "
            "month, divided by how much they swung. It holds the top 10, and holds less in shares when they swing "
            "hard.",
            "Over 2012–2022 it earned 10.7% a year after tax, close to the index fund's 11.0%, with a smaller worst "
            "fall: 23.5% against 38.5%. On its one final test, 2023–2026, its worst fall was 18.1% against the index "
            "fund's 15.8%, so it failed.",
            "A paper test from 31 December 2026 follows it on new prices with no real money. It is judged after 36 "
            "monthly returns, in early 2030.",
        ),
        ("The Momentum tab shows its status and the paper test's progress. It gives no instructions.",),
    ),
    Lesson(
        "large-shares", "Why large shares only",
        "The rules were built and tested on Nifty 50 shares. Outside them, nothing here has been tested.",
        (
            "Large companies trade in big volumes, so the gap between the buying and selling price is small and a "
            "stop-loss is more likely to fill near its price.",
            "Small companies can also swing much further in a day, which makes a stop-loss less reliable.",
            "Every rule here was built and tested on Nifty 50 shares. A share outside them is outside everything the "
            "app knows.",
        ),
        ("Check a trade fails any share that is not in config/nifty50.csv.",),
    ),
)

BY_SLUG = {lesson.slug: lesson for lesson in LESSONS}

# Which lesson each part of the screens links to.
FOR_INSTRUCTION = {"buy": "risk-per-trade", "sell": "stop-loss", "invest": "index-fund-sip", "wait": "nothing-to-do",
                   "nothing": "nothing-to-do"}
FOR_CHECK = {
    "Emergency fund": "emergency-fund",
    "Source": "tips-fno-intraday",
    "Tested rule": "tested-rules",
    "Large share": "large-shares",
    "Stop-loss": "stop-loss",
    "Loss at the stop": "risk-per-trade",
    "Daily and total limits": "risk-per-trade",
    "Losing streak": "losing-streaks",
    "Charges": "costs",
    "Trading money cap": "index-fund-sip",
}


def link(slug: str | None) -> dict | None:
    """A link to a lesson for the screens, or None."""
    if slug is None:
        return None
    lesson = BY_SLUG[slug]
    return {"slug": slug, "title": lesson.title, "href": f"/learn#{slug}"}


def as_json() -> list[dict]:
    return [{"slug": l.slug, "title": l.title, "summary": l.summary, "body": list(l.body), "in_app": list(l.in_app),
             "sources": [{"label": label, "url": url} for label, url in l.sources]} for l in LESSONS]
