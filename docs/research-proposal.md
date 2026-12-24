# Proposal: research-based momentum logic

Status: **run on the development period, 2026-12-24** (decisions in
docs/decisions.md were committed before the run). Results:
`python -m tradeguide.backtest.momentum` → reports/momentum-development.md.
The untouched period stays untouched.

## What the evidence so far says

| Tested on 2012–2022 | After tax | Worst fall |
| --- | ---: | ---: |
| Swing rules (breakout, hammer), original and revised | all lose | — |
| Momentum A, plain | +12.2% a year | 40.6% |
| Momentum C, return ÷ volatility | +14.3% a year | 38.7% |
| Nifty 50 index fund | +11.0% a year | 38.5% |

Short swing trades lose to charges: ₹83–109 a trade against a ₹500 planned loss.
Monthly momentum holds for months (304–344 days on average), so charges matter
far less, and it beat the index after tax. Its problem is the worst fall. So the
logic worth building is **momentum with better risk control**, not more
indicators on short trades.

## How the suggested resources are used

| Resource | Use | Why |
| --- | --- | --- |
| SSRN, Quantpedia, journal papers | **Ideas, re-implemented here** | Published methods; the three variants below come from them |
| NSE's [momentum index whitepaper](https://www.niftyindices.com/docs/default-source/indices/nifty200-momentum-30/momentum-strategy-whitepaper_2026.pdf) | A reference for how NSE builds Indian momentum indices | Official, Indian, documented |
| VectorBT, QuantConnect | Possible independent cross-check of this backtest, later | Its licence is non-standard ("Other" on GitHub): read it before any use |
| TradingView scripts | Ideas only, never copied | Each script carries its own licence |
| OpenAlgo | **Not used** | AGPL-3.0, and it exists to place orders, which this app must never do |
| sushant1827/Trading_Strategies | **Not used** | No licence, so no permission to reuse the code |
| Tradetron, Streak, AlgoTest | **Not used** | Built for F&O, intraday and automatic orders, all out of scope in the spec |

Intraday scalping and options stay out of scope (spec: "Out of scope: F&O,
intraday scalping, automatic orders"). The app already uses 15-minute candles
the in-scope way: to time an entry for a trade held for days.

## Proposed variants (at most 3, numbers fixed now)

Common to all: Nifty 50 members as they stood each month; rank on the last
trading day using closes up to that day; trade at the next open; top 10 equal
slots; sell below rank 20 or on leaving the index; ₹5,00,000 start; Angel One
charges, 0.1% slippage, today's tax rules; cash earns nothing.

1. **D. Volatility-managed momentum.** Momentum C, but each month the share of
   money invested is scaled so the strategy's own daily-return volatility over
   the past 126 trading days would be 12% a year, capped at 100% invested (no
   borrowing); the rest stays in cash. Source: Barroso and Santa-Clara,
   ["Momentum has its moments"](https://econpapers.repec.org/RePEc:eee:jfinec:v:116:y:2015:i:1:p:111-120),
   Journal of Financial Economics 2015. They report that managing this risk
   "virtually eliminates crashes". The 12% target comes from secondary
   summaries ([Alpha Architect](https://alphaarchitect.com/avoiding-momentum-crashes/));
   check it against the paper before running.
2. **E. 52-week-high momentum.** Rank by the close divided by the highest close
   of the past 252 days, instead of past return. Source: George and Hwang,
   ["The 52-week high and momentum investing"](https://www.bauer.uh.edu/tgeorge/papers/gh5-paper.pdf),
   Journal of Finance 2004. There is an Indian test in
   [Raju, SSRN 4587697](https://www.scribd.com/document/694152012/SSRN-id4587697)
   (seen only via a copy; verify on SSRN).
3. **F. Relative plus absolute momentum.** Momentum A, but a top-10 share is
   held only if its own 12-to-1-month return is above zero; otherwise that slot
   stays in cash. Source: Sehgal, Pandey and Sen,
   [International Journal of Emerging Markets 2024](https://www.emerald.com/insight/content/doi/10.1108/IJOEM-09-2023-1518/full/html),
   which finds combined relative and absolute momentum beats plain momentum in India.

Choosing momentum C as D's base uses development results, a mild form of
fitting to the past. The untouched final test is what guards against it.

## Decisions needed before running

1. **The 1% worst-fall limit.** No stock strategy can pass it: the index fund
   itself fell 38.5%, and even variant D will likely fall well over 1%. Options:
   keep 1% (then the answer is "don't trade stocks"), or set a limit you could
   live with, such as "no worse than the index fund's worst fall" or a fixed
   percentage.
2. **A risk rule for momentum.** The ₹500 / ₹1,000 / ₹2,000 limits were built
   for stop-loss trades. For momentum, the natural rule is portfolio-level: how
   much money goes in, and a pause if the portfolio falls a set percentage from
   its peak.
3. **Approval of variants D, E and F** as written, or changes to them.
4. **Your review of `config/nifty50_history.csv`**, which every momentum result
   depends on.
