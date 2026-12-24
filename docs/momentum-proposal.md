# Proposal: monthly momentum on the Nifty 50

Status: **approved for testing ("Test momentum", 2026-12-24) and run on the
development period only.** Results: `python -m tradeguide.backtest.momentum`
writes reports/momentum-development.md. The membership file it uses has not
been reviewed by you, and no risk rule for momentum is decided. Readings made
while building are in docs/decisions.md. The untouched period stays untouched.

## Why this needs the index as it stood each month

Momentum buys recent winners. Today's Nifty 50 is made of past winners, many of
which were not in the index when they were rising (Bajaj Finance joined in
2017, Adani Enterprises and Apollo Hospitals in 2022, Trent in 2025). A
momentum test on today's list would buy them from their past, and would never
hold the losers that were dropped (Yes Bank, Zee, Vedanta). That makes a good
result close to meaningless.

So the main test uses **the Nifty 50 membership as it stood on each rebalance
date**, built as `config/nifty50_history.csv` (date, symbol added, symbol
removed):

- Source: Wikipedia's "List of replacements since 2005" on the NIFTY 50 page,
  checked against NSE's index press releases where they can be reached. The
  Wikipedia table loses which name pairs with which when several change on one
  day, so each such row needs checking. You review the file before any run.
- Prices for former members come from Angel One where the share still trades
  (for example Yes Bank, Zee, IOC, GAIL, Wipro). Some are gone or renamed: HDFC
  Ltd merged into HDFC Bank in 2023, Cairn India into Vedanta in 2016, Bharti
  Infratel became Indus Towers. Where a former member has no data, the test
  skips it, lists every month it would have been eligible, and says how often
  it would have ranked in the top 10 if that can be told.
- The same variants are also run on today's list, **only to show how much the
  bias inflates the result.** That run is never used to choose anything.

## Rules common to all variants

| Item | Rule |
| --- | --- |
| Universe | Nifty 50 members on the rebalance date |
| Rebalance | Ranked on the last trading day of each month, using closes up to that day; trades at the next trading day's open |
| Ranking score | Return from the close 12 months ago to the close 1 month ago (252 to 21 trading days back). Skipping the latest month is the usual momentum definition. A share needs 12 months of prices to be ranked |
| Buy | Hold the top 10. A share enters when it ranks in the top 10 and is not held |
| Sell | At a month end, sell a holding that ranks below 20th, or has left the index. The gap between 10 and 20 cuts turnover and charges |
| Stop-loss | None. Exits happen only at month ends |
| Position size | Capital split into 10 equal slots. A new buy gets one slot, sized as today's portfolio value ÷ 10, in whole shares. Kept holdings are not topped up or trimmed |
| Cash | Money not in shares earns nothing (stated, not modelled) |
| Capital for the test | ₹5,00,000 (10 slots of the ₹50,000 placeholder). Results are also shown as percentages |
| Costs | The same Angel One delivery charges and 0.1% slippage per side as the swing rules |
| Tax | Each sale is short-term (held 12 months or less) or long-term, at today's rates, with losses carried forward, as in the study |

## The three variants

1. **A. Plain momentum.** The rules above, always invested.
2. **B. With a market filter.** As A, but at a month end when the Nifty 50
   closes below its 200-day average, sell everything and hold cash. Buy again
   at the first month end when it closes above.
3. **C. Steadier winners.** As A, but the score is the 12-to-1-month return
   divided by the volatility of daily returns over the same period. It prefers
   shares that rose smoothly over those that jumped.

No other variant is run. Parameters (10 holdings, rank 20 exit, 12-1 months,
200 days) are fixed now and not tuned.

## What the report will show

For each variant on the point-in-time universe, beside the Nifty 50 index fund
(same ₹5,00,000, 0.22% fee, after tax):

- money at the end before and after tax, yearly return, total charges, tax paid
- worst fall in rupees and percent, and the longest time below a previous peak
- trades per year and average holding time
- every year's return beside the index's
- the same figures on today's list, labelled as biased, with the difference

## Conflict with the current risk rules — needs your decision

The app's limits (₹500 per trade, ₹1,000 a day, ₹2,000 total stop) were built
for stop-loss swing trades. Momentum has no stop, so it has no "planned loss"
per trade. A ₹5,00,000 portfolio routinely moves more than ₹2,000 in a day, and
the Nifty 50 itself fell 38% from a peak during 2012–2022. Before running, you
need to choose one of:

- size the whole momentum portfolio so that a fall like the index's worst stays
  within what you accept (for example, a ₹2,000 total stop allows only a few
  thousand rupees in it);
- or set a separate rule for this strategy, such as a portfolio worst-fall stop
  (pause when it is X% below its peak), and keep the swing limits for swing
  trades only.

If approved, the ranking and rebalance logic goes into the one rule engine, so
the backtest and any later live use run the same code.
