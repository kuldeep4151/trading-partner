# Decisions

Rulings on points the spec left open, and changes to it. Newest first. Every
number named here lives in `config/settings.toml`.

## 2026-12-26 · Phase 2: lessons and the monthly review (readings, to review)

Your instruction: "next", phase 2 of the plan. Screens only: no rule, number
or gate changes, and nothing new is stored. The charges check stays at 10%, as
recorded, until you decide otherwise.

**Learn (`/learn`).** Twelve short lessons in plain words, as fixed text in
`web/lessons.py`:
- why the app usually says "Nothing to do";
- index funds and the SIP;
- the emergency fund;
- risk per trade;
- the stop-loss;
- charges;
- what "tested" means;
- tips, F&O and intraday;
- losing streaks and the review;
- reading the chart;
- momentum and the paper test;
- why large shares only.

Every figure in them comes from this project's records (this file, the README)
or a linked source: SEBI's two studies of individual traders. Each screen links
to the lesson it relates to:
- Today's instruction, by its kind;
- the "Before you trade" card and the pause;
- each failed or warned check on Check a trade;
- the Plan cards, the chart, the past record and the momentum page.

Lessons explain; they never recommend a trade.

**Review (`/review`)**, one month at a time: this month by default, or any
month with activity.

- **Your SIP:** what you recorded against your plan, and the streak.
- **Trades closed that month:**
  - where each came from: an app signal, or the source chosen on Check a trade;
  - days held and how it ended: stop, target, time limit (held for at least
    `exit.max_holding_days`), or sold early by hand;
  - result after charges, and the charges (the result before charges minus the
    recorded result after them).
- **The index fund alongside:** the Nifty 50's move on the same money over the
  same days, from its stored closes (buy day to sale day), before fund costs.
  Not shown in the sample session, which has no index prices. Trades the stored
  closes do not reach yet are left out of the total, and the page says so.
- **What the rules said and what you did:**
  - that month's signals, by status;
  - trade checks, by verdict;
  - trades recorded after a "Don't trade" verdict, matched to the latest check
    before them with the same share, prices and quantity;
  - the reviews you wrote.
- **Notes:** a few fixed-text sentences from these numbers. No score.

## 2026-12-26 · Phase 1: your plan and guardrails (fixed before any code)

Your approval ("go") of the phase 1 plan: for you only, on this computer. No
rule, backtest or paper test changes. The new guardrails act on the screens
only; the risk code the backtests use is not changed, so every result stays
the same. Numbers are in `[invest]` and `[guard]`.

**Your figures.** Monthly expenses, emergency fund, monthly SIP amount and day
(1–28), your index fund's value and the money you keep for trading. Saved in
`data/plan.sqlite` (readable by you only, git-ignored); the sample session uses
`data/plan-sample.sqlite`. Every save is kept, never overwritten. Personal
figures never go in `config/`, because the repository is public.
`python -m tradeguide.data delete --plan` deletes them.

**Plan tab (`/plan`)**

- Emergency fund target: `emergency_months` (6) × monthly expenses. While it is
  short, trade checks fail and the app's buys are blocked.
- SIP: due from your SIP day until you record it that month ("I invested it",
  with the amount you actually put in). A month with no record breaks the
  streak. The app never chooses the amount.
- What to look for in a fund: it tracks the Nifty 50, it is a direct plan, and
  it has a low expense ratio and low tracking error. No fund is named.
- Everything invested = your index fund's value + your trading money. Money in
  trades, at buy prices, may be at most `trading_cap_pct` (10%) of it.

**Check a trade (`/check`)**, for an idea that is not on the Today screen.
Every check is shown with its reason:

| Check | Fails when |
| --- | --- |
| Emergency fund | No plan yet, or the fund is short |
| Source | A tip, F&O or intraday |
| Tested rule | Never fails: a warning for your own idea, passed for a buy the Today screen shows |
| Large share | Not in `config/nifty50.csv` |
| Stop-loss | Missing, or not below the buy price |
| Loss at the stop | Over `risk.risk_per_trade` (₹500) |
| Daily and total limits | The existing ₹1,000 a day and ₹2,000 total, as for the app's buys |
| Losing streak | `loss_streak_pause` (2) losing trades in a row, after charges, since your last review |
| Charges | Round-trip charges, bought at your price and sold at the stop, above `max_charges_to_risk_pct` (10%) of the loss at the stop (the same estimate as revision A) |
| Trading money cap | No plan yet, or money in trades including this one above the cap |

- Verdict: any failure → "Don't trade". Otherwise "Within your limits, but no
  tested rule supports it" for your own idea, or "Matches a buy on the Today
  screen" for an app signal. It never says "buy".
- Every check is logged in the journal, for the monthly review (phase 2).
- "I placed this trade" records it in the journal with its stop and a target of
  2× the risk, so Today tracks its exit and the limits count it. It can be used
  after any verdict: recording keeps the journal honest; it does not approve
  the trade. (Reading made while planning: without it the limits could never
  see trades that are not the app's.)

**Today**

- A due SIP is an instruction, after sells and before buys. A SIP does not
  depend on share prices, so when prices are stale or holdings differ, the SIP
  comes first and that warning next. (Reading: otherwise, with no live feed
  until stage 4, the SIP could never show in market hours.)
- The app's buys are also blocked, with the reason, when there is no plan, the
  emergency fund is short, the losing-streak pause is on, or the trading money
  cap would be exceeded. These checks come after the existing loss limits.
- "I've reviewed my losses" lifts the losing-streak pause and the ₹2,000 total
  stop. It needs a note of at least `min_review_note_chars` (20) characters and
  works from `review_wait_days` (1) trading day after your last sale. Notes are
  kept in the journal.
- A "Before you trade" card shows the limits in use, any pause, and a link to
  Check a trade. Each holding gets "I sold it", for a sale before its stop,
  target or time limit.

**Sample session:** a made-up plan with a full emergency fund and this month's
SIP already recorded, and practice controls to make the SIP due, make the
emergency fund short or full, and add two losing trades.

## 2026-12-26 · Machine learning: failed its development test, dropped (your instruction)

**Correction.** The first version of this entry (commit 7b8deca) said no model
had run. That was wrong. Stage 1 of [ml-plan.md](ml-plan.md) ran on
2026-12-25, on the development period only, and both main models failed:

| Model (main) | Pass marks it failed | Result |
| --- | --- | --- |
| Ridge, may only skip momentum D's buys (decisions 2015-03 to 2022-12) | Skill, after tax vs plain D, worst fall, after tax vs the index fund | Information coefficient 0.047, t-statistic 1.89 (needs 2). ₹8,26,373 after tax, against plain D's ₹8,32,984 and the index fund's ₹9,93,877. Worst fall 24.2% against D's 23.5% |
| Logistic regression, may only skip breakout and hammer signals (2016–2022) | Profit after costs on every rule; worst fall on breakout and both; 100 trades on hammer | Breakout −₹34,013 on 294 trades; hammer −₹13,413 on 58; both −₹34,636 on 299 |

The comparison models (gradient boosting) lost less but could not pass, by
design. As the plan requires, both parts were dropped: no forward test, nothing
on the screens. Reports stay on this computer in `reports/ml-momentum.md`,
`reports/ml-swing.md` and `reports/ml-stage1.json`.

The ML code was then deleted without being committed, but some pieces were
left behind. They broke the scheduled paper update on 2026-12-25. On
2026-12-26, at your instruction ("drop the ml work"), the leftovers were
removed: the `[ml_momentum]` and `[ml_swing]` settings, the scikit-learn
dependency and a hook in the momentum backtest. The deleted
[ml-plan.md](ml-plan.md) and [research-log.md](research-log.md) were restored
as the record. The forward paper test of momentum D is unchanged, and its
update works again.

## 2026-12-25 · Intraday trading considered and dropped (your instruction)

A plan for intraday trading of large NSE shares (three exact rules, a
walk-forward backtest, an ML filter, then practice signals and 1-share trades)
was drafted and not approved: "drop intraday trading". No code, settings or
data were added. The draft itself advised against it: SEBI's study of FY2022-23
found 71% of individual intraday traders in the equity cash segment lost money,
and Angel One's intraday charges plus 0.1% slippage each side would take about
half of a ₹250 risk on each trade. Intraday stays out of scope, as in the spec.

## 2026-12-25 · Machine learning: pre-registered before any code

Your approved plan: an ML model that may only skip momentum D's buys (main:
ridge regression), and one that may only skip breakout and hammer signals
(main: logistic regression), each with one comparison model. scikit-learn
1.10.0 added and pinned. Stage 1 runs on the development period only; a part
whose main model fails is dropped. A part that passes is paper-tested forward
from 2027-01-29. Every feature, setting and pass mark is fixed in
[ml-plan.md](ml-plan.md); every version ever tested is counted in
[research-log.md](research-log.md) (30). No language model; nothing leaves this
computer.

## 2026-12-24 · Screens redesign (readings made while building, to review)

Your instruction: "make a proper UI/UX for the application". No rule, number or
gate changed; the screens show the same advice, in the same order.

- **One top bar on every screen:** Today, Charts and journal, Momentum; LIVE or
  SAMPLE DATA; and the market's state (open, closed, or "Disconnected" when the
  screens lose the app). The sample notice is a striped banner under it.
- **Notes carry a tone** ("sample", "info", "warn") in `/api/state`, so the
  screens can show them as a banner or callouts. "The market is closed" moved
  from the notes to the top bar (`market_open`).
- **Confirmation forms** are dialogs. They say the app cannot place orders,
  check the price (above the trigger, up to the highest buy) and quantity as
  you type, show the cost and the loss at the stop, and keep the confirm button
  off until the entry is allowed. The server still checks everything; its
  refusal shows inside the form. The buy confirmation now carries the trigger.
- **Holdings** show where the price sits between stop and target, with your buy
  price marked, and the gain or loss before charges.
- **Chart** is drawn at its width on screen (text stays readable on a phone),
  with price gridlines, month labels, labels for each level joined to their
  line, a readout of each day's prices on pointing or with the arrow keys, and
  the same prices as a table.
- **Momentum page** adds the final test's after-tax values beside the index
  fund's (from `reports/momentum-final-test.json`) and the paper test's
  milestones; once it runs, a bar of monthly returns out of 36.
- **Still true:** standard library only, no outside scripts, styles or fonts,
  no inline scripts or styles (a test checks), text inserted as text only,
  light and dark follow the computer's setting.

## 2026-12-24 · Next step after the final test (your instruction: "implement best of it")

Chosen by Claude: (1) the app's answer stays "don't trade", now with the reason
that every tested rule did worse than a Nifty 50 index fund after costs and
tax; (2) a forward paper test of momentum D (F as comparison), pre-registered in
[paper-test.md](paper-test.md) before any code, starting with the decision on
2026-12-31 and judged after at least 36 monthly returns. No real money.

## 2026-12-24 · Momentum D: the one final test — FAIL

Run once, at your instruction, on the untouched period with every rule exactly
as committed (`python -m tradeguide.backtest.momentum --final`). First trades
2023-02-01, data up to 2026-12-23, ₹5,00,000 start.

| Check | Result |
| --- | --- |
| Monthly returns | 46 (needs 36): pass |
| Completed trades | 85 (needs 50): pass |
| Profit after all costs | ₹1,65,956 before tax: pass |
| Worst fall | 18.1% (needs no worse than the index fund's 15.8%): **FAIL** |

After tax: ₹6,41,002 against the index fund's ₹6,99,331. Sharpe 0.77, Calmar
0.42, correlation with the Nifty 50 0.86. The risk pause never fired.

Accepted without data, because Angel One has no instrument for them: HDFC Ltd
(a member until its 2023 merger) and LTIMindtree (a member July 2023 to March
2025). The test could not see what they did while in the index.

**Consequence:** momentum D gives no instructions (spec: a rule that fails
shows no signals). The 2023–2026 data has now been used and is no longer
untouched, so any changed strategy must be judged on data from after
2026-12-23, for example by paper trading forward. No rule has passed.

## 2026-12-24 · Momentum pass rule, fixed before any final test (your decisions)

From your review of the D, E, F results. Recorded before the final test is
coded or run.

1. **Pass rule for monthly momentum** (replaces the 100-trade count for this
   strategy only; swing rules keep 100 trades). On the untouched period:
   - at least **36 monthly returns** (all 48 expected from 2023 to 2026);
   - at least **50 completed trades** (sells of a whole holding; trims don't count);
   - a profit after all costs;
   - a worst fall no worse than the Nifty 50 index fund's over the same period.
   Also reported, not judged: Sharpe ratio of monthly returns (no risk-free
   rate, since idle cash earns 0%), Calmar ratio (yearly return ÷ worst fall),
   correlation of monthly returns with the Nifty 50, and whether it beats the
   index fund after tax.
2. **The 12% volatility target stays as committed.** No re-tuning on 2012–2022.
3. **Idle cash earns 0% in the backtest.** AMFI publishes liquid-fund prices,
   but its terms allow only personal, non-commercial use and say "You shall not
   store electronically any significant portion of any part of the Site", so
   its data is not used without your decision. 0% understates D a little.
4. **The final test runs on D with the risk pause only**, once, with no
   parameter changes beforehand. It runs only when you say so.
5. **Live sizing:** momentum's real capital is yours to set
   (`momentum.capital_is_placeholder = true` until then). Each holding is an
   equal share of the momentum money, scaled by D's invested share, not a
   fixed rupee amount.
6. **Before the final test, one more download is needed.** Former members'
   prices were fetched only to 2022-12-31, and LTIMindtree (a member from
   July 2023 to March 2025) has none. `fetch --former-members --for-final-test`
   downloads them through today. The final mode refuses to run while any member
   of the untouched period lacks prices, unless accepted by name with
   `--allow-gap` (HDFC Ltd has no Angel One data at all).
7. **Screens:** momentum gets its own page, separate from the daily swing feed.
   It gives no instructions until D has passed its final test and the capital
   is set.

## 2026-12-24 · Momentum D, E, F: decisions made by Claude at your request, before any run

You asked me to "do the best I can to make it work" on four open decisions.
These are my choices, recorded and committed **before** variants D, E and F were
coded or run. Change any of them in config/settings.toml.

1. **Worst-fall limit (replaces 1%).** A strategy passes this check if its worst
   fall is **no worse than the Nifty 50 index fund's worst fall over the same
   period** (`backtest.max_drawdown_vs_index = true`). Why: the index fund is
   the alternative to doing nothing, and at 1% no stock strategy, not even the
   index itself (38.5%), can pass. Your 1% stays in the file
   (`max_drawdown_pct`) and returns if the switch is set to false.
2. **Risk rule for momentum.**
   - Money: its own capital (`momentum.capital`), ₹5,00,000 for backtests; the
     real amount is yours to set, like money per trade. No borrowing.
   - Pause: if the portfolio's value falls **25%** below its highest close since
     it last started, sell everything at the next open. It re-enters at the
     next monthly rebalance (live: only after you review); the peak then starts
     afresh. 25% sits well inside the index fund's 38.5% worst fall, so a
     paused strategy can still pass the limit above.
   - The ₹500 / ₹1,000 / ₹2,000 limits stay for swing trades only.
3. **Variants D, E and F as written** in docs/research-proposal.md, each with
   the pause:
   - D. Momentum C's ranking; each month the money in shares is scaled so the
     chosen 10's equal-weight daily returns over the past 126 trading days
     would have a volatility of 12% a year, capped at 100% (no borrowing). A
     kept holding is trimmed or topped up only when it is more than 25% away
     from its target, to limit charges. The 126-day window is confirmed by
     Bianchi et al. (2022), describing "the six-months realised volatility
     rv126" in Barroso and Santa-Clara; the 12% target comes from secondary
     summaries, because the original paper's repository page could not be read
     (bot check). The paper studies a long-short portfolio; this is the
     long-only version.
   - E. Rank by the close divided by the highest close of the past 252 days.
   - F. Momentum A's ranking, holding a share only while its own 12-to-1-month
     return is above zero; empty slots stay in cash.
   - **Main version: D with the pause.** E and F, and D without the pause, are
     comparisons only.
4. **Membership file.** Before trusting results, check that every month-end has
   50 members, list members without prices, and compare the monthly return of
   an equal-weight basket of each month's members with the Nifty 50's. The
   month-by-month list should track the index more closely than today's list
   does. You can still review the file yourself; these checks don't replace that.

**Outcome on the development period** (after the decisions above were
committed): D, the main version, earned +10.7% a year after tax against the
index fund's +11.0%, with a worst fall of 23.5% against 38.5%, holding 71% of
its money in shares on average. Its risk pause never fired (its worst fall
stayed under 25%). F earned +11.2% with a 31.3% worst fall; E +9.2% with 26.1%.
An equal-weight basket of the month-by-month members tracked the Nifty 50 more
closely (correlation 0.966, tracking difference 4.9% a year) than today's list
(0.957, 5.2%), whose basket ran 7.4% a year ahead of the index: the
survivorship bias.

**Not changed (yours to decide):** the spec's pass test needs at least 100
trades on the untouched data. At momentum's turnover (about 10–19 buys a
year in the development runs), four untouched years would give roughly 40–80
completed trades, so momentum will likely fail on count alone. That rule
protects against luck, so I have not changed it.

## 2026-12-24 · Stage 3: the screens (readings made while building, to review)

- **Local web app, standard library only.** `python -m tradeguide.web` serves
  the simple view at `/` and the detailed screen at `/detail` on
  `127.0.0.1:8420`. No new dependency. It refuses any request whose Host is not
  this computer and any post from another site, and sends a strict
  content-security policy (no outside scripts, styles or CDNs).
- **Order of instructions:** stale prices → holdings mismatch → sells → buys →
  "Nothing to do now". One is shown at a time, with a count of those waiting.
- **Gating.** A buy is shown only for a rule listed as passed in
  `reports/final-test.json` (none yet), and never while money per trade is a
  placeholder. Your data therefore shows "Nothing to do now". The sample session
  (`--sample`) shows the engine's signals on made-up data, labelled "SAMPLE DATA.
  The rules have not passed their tests: these signals are for trying the
  screens only", with controls to move prices, stop the feed and fake a holdings
  mismatch. Only the simple rules (breakout, hammer) feed the screens for now.
- **Stale data.** In market hours (weekdays 09:15–15:30 India time; exchange
  holidays not known yet) a quote older than 60 seconds, or no quote at all,
  shows "Wait. Don't trade." and hides buys and upcoming setups. Stage 3 has no
  live feed, so your data says "Wait" in market hours and "Nothing to do now"
  after the close. The sample market is treated as always open.
- **Buys.** "I bought it" opens a confirmation with price, quantity, stop-loss
  and the loss at the stop. The app refuses a price outside trigger to highest
  buy price, more shares than the rules allow, or a trade over the loss limits.
  The target is 2R from the price you enter.
- **Sells.** Shown when the price reaches the stop or target, or after 10
  trading days held (weekdays; holidays not counted yet). The result is
  recorded after estimated Angel One charges.
- **Holdings.** Angel One's holdings are not read until stage 4; the screens say
  so. When they are known and differ, advice waits until you confirm.
- **Journal.** Every signal shown, skipped or bought, and every trade, goes to
  `data/journal.sqlite` (0600, git-ignored). Sample sessions use
  `data/journal-sample.sqlite`, so made-up trades never mix with real ones.
- **Explanations** are fixed text templates filled with the engine's numbers and
  rule-check details. No AI text.
- **Stubbed for stage 4:** sound and desktop alerts, the live price feed, reading
  holdings from Angel One, exchange holidays.

## 2026-12-24 · Swing-rule revisions: pre-registered before any run

You asked to revise the swing rules. These revisions, their numbers and the
main revised version are fixed here, and committed, before any revised run.
Each is one fixed set of numbers chosen from the development study's evidence;
nothing is searched or tuned. Development period only (signals 2012-01-01 to
2022-12-31). The untouched period stays untouched. All revisions are off by
default (`[revision]` in config/settings.toml), so the original rules and every
existing report are unchanged.

Evidence used (reports/study-development.md):

- Both rules are close to flat before costs (breakout -₹10,544 on 558 trades,
  hammer -₹12,545 on 368), and charges turn that into a clear loss (₹46,382 and
  ₹40,125, about ₹83 and ₹109 a trade, or roughly a fifth of the ₹500 risk).
- A target win nets only about 1.6× the risk after slippage, rounding and
  charges; a stop-out costs about ₹560 net.
- Trades still open at the 10-day limit were positive before costs (breakout:
  179 trades, +₹27,076, about +₹151 each; hammer: 56 trades, +₹13,126).
- The Nifty 200-day filter cut trades by about 20% without improving the
  result before costs, so it is not used here.

Revisions (each applies to both the breakout and the hammer rule):

- **A. Charges filter.** Skip a signal whose estimated round-trip charges
  exceed **10%** of its planned loss. Charges are estimated when the signal is
  made, for its quantity bought at the highest allowed price and sold at the
  stop. Why: charges are about a fifth of R on average; tight stops mean large
  positions and large charges for the same ₹500 risk.
- **B. Bigger target, longer hold.** Target **3×** the risk (instead of 2×),
  time limit **20** trading days (instead of 10). Why: a 2× target nets only
  about 1.6R, and trades that survive 10 days were still gaining before costs.
- **C. A and B together.** **This is the main revised version.** A and B are
  comparisons only.

Judged per rule with the existing pass-test preview: at least 100 trades,
profit after all costs, and a worst fall within 1% of the most money in trades
at once. Compared with the original rules and a Nifty 50 index fund after
costs and tax.

## 2026-12-24 · Momentum test: readings made while building (to review)

The rules are as written in [momentum-proposal.md](momentum-proposal.md),
variants A, B and C only, settings in `[momentum]`. Development period only.

**Membership (config/nifty50_history.csv)**

- Built from the raw wikitext of Wikipedia's NIFTY 50 "List of replacements
  since 2005" (fetched 2026-12-24), which pairs each excluded share with its
  replacement and date. Each row keeps the article's own reference link.
  **Not checked against NSE's press releases, and not reviewed by you yet.**
- A change dated D is in effect from D: the added share is a member on D.
- Membership is rebuilt backwards from today's 50 (config/nifty50.csv). Every
  step checks that the added share is present and the removed one absent, and
  every month-end 2011–2022 has exactly 50 members. All checks pass.
- Names mapped to today's symbols: United Spirits → UNITDSPR, Idea Cellular →
  IDEA, Bharti Infratel → INDUSTOWER, Indiabulls Housing Finance → SAMMAANCAP,
  Vedanta and Sesa Goa → VEDL, Tata Motors → TMPV. The full mapping is in each
  row's note. No name was left unmapped.
- NSE's temporary additions for demergers, if any, are not in Wikipedia's list.

**Former members' prices**

- `python -m tradeguide.data fetch --former-members` downloads daily candles
  for the 43 shares that were members during 2011–2022 but are not now, up to
  2022-12-31 only. RCOM and RELINFRA come from NSE's "BE" series.
- No Angel One instrument, so no data: CAIRN, HDFC, IDFC, JPASSOCIAT, RANBAXY,
  RELCAPITAL, STER. HDFC Ltd was a member for the whole development period, so
  every rebalance misses at least one member.
- Price gaps over 25% that match no usual split or bonus are kept as real
  moves for this test instead of leaving the share out, so collapses stay in.

**Trading**

- Rank on each month's last trading day (Nifty 50 index calendar) with closes
  up to that day; trade at the next day's open. Sells first, then buys.
- A share is ranked only with prices on both ends of its 12-to-1-month span and
  no missing close in it (closes carried forward at most 5 days). A held share
  that cannot be ranked is sold.
- New buys get portfolio value at that open ÷ 10, in whole shares, limited by
  cash. Kept holdings are not topped up or trimmed.
- Variant B: at a month end with the Nifty 50 at or below its 200-day average,
  sell everything and stay in cash (no interest) until a month end above it.
- Everything still held is sold at the close of 2022-12-30 so the after-tax
  figure is comparable with the index fund, which is also sold then.
- Charges per side from the same Angel One rates (`one_side_charges`). Tax per
  sale: long-term if held more than 365 days; brokerage and other charges reduce
  the gain, STT does not; losses carried forward 8 years; today's rates.
- The index fund uses the same ₹5,00,000 from the first trading day, the 0.22%
  yearly fee, price index without dividends.
- The worst-fall limit is compared with 1% of the most money each variant had
  in shares at once, as you ruled.

## 2026-12-24 · Worst-fall limit and money per trade (your rulings)

- **Worst fall:** at most **1% of the most money a rule had in trades at
  once** (`backtest.max_drawdown_pct = 1.0`). It is measured on cumulative
  profit after costs, from its highest point. For scale: one ₹500 stop-out on
  ₹40,000 in trades already breaks it, and the Nifty 50 index fund fell 38% at
  its worst over 2012–2022. In practice almost no rule with stop-losses of up to
  ₹500 can pass at this limit.
- **Money per trade:** to be decided later. ₹50,000 stays a backtest-only
  placeholder (`money_per_trade_is_placeholder = true`), and the app must not
  give real-trade instructions until you set it.

## 2026-12-24 · Event dates (your rulings)

- **RBI:** rbi.org.in, approved, with acknowledgement. Scheduled policy
  decisions block (signal day and the next 2 trading days); unscheduled ones are
  listed separately and never block. Every date has its RBI press-release link
  in `config/events/rbi.csv`. Method, classification and gaps:
  [events-sources.md](events-sources.md).
- **Results:** no historical dates. In the backtest the check is "not tested"
  and every situation result is provisional. Live, a buy is blocked if the share
  has no confirmed upcoming results date in `config/events/results.csv`, and the
  app asks you to add it.
- NSE and BSE are not scraped.

## 2026-12-24 · Situation-based logic: readings (approved) and the main version

Recorded before any run of this logic. Spec section: "Situation-based
decision logic" in docs/spec.md. Every number is in `[situation]` in
config/settings.toml.

**Main version, fixed now:** intraday checks on, standard exits (stop, 2R
target, 10-day limit), signals from 2016-01-01 to 2022-12-31 (development
period). Every other run is a comparison only and is never used to choose:

- the same logic without intraday checks (daily entry), 2016–2022;
- the extra exit (close below the last higher swing low), intraday on, 2016–2022;
- daily-only, 2012–2022, reported separately;
- the two simple rules and a Nifty 50 index fund over the same periods.

Any result without past results and RBI dates is labelled **provisional**.
The final test stays unrun.

**Readings** (numbers match the list approved on 2026-12-24)

1. Bid-ask spread is live-only: treated as passed in the backtest, and labelled.
2. Without event files, runs are labelled "events not checked" and provisional.
   With them, a missing date fails.
3. Intraday on and off are compared on the same 2016–2022 period. 2012–2022
   daily-only is reported separately.
4. A results announcement on the signal day or in the next 10 trading days
   blocks; an RBI decision on the signal day or in the next 2 trading days blocks.
5. The 3-candle swing (strict extreme of 3 candles each side, known 3 days
   later) is used for trend structure. Support and resistance keep the
   1-candle swing and the 40-day, 2-touch, 1% rule.
6. Downtrend or uptrend structure: the last two confirmed swing highs fall
   (rise) and the last two confirmed swing lows fall (rise).
7. Weekly candles from completed weeks only (a week counts as complete on its
   Friday). The 30-week average is rising when this week's value is above last
   week's. All uptrend conditions must hold.
8. ADX(14), Wilder. Between 20 and 25 and not a downtrend: Unclear.
9. Range support and resistance use the current level rule.
10. Breakout: current resistance rule; RSI 50–70 inclusive; MACD 12/26/9;
    Bollinger 20 days, 2 standard deviations, width = (upper − lower) ÷ middle;
    a squeeze is a day whose width is at or below the 20th percentile of the
    120 days ending that day, on any of the last 10 days including the signal day.
11. Pullback: the latest confirmed swing high and the swing low before it set
    the retracement. **The lowest low from the day after the swing high to the
    trigger day must lie in the 38.2–61.8% zone.** The trigger candle's low is
    within 1% of the 20 EMA, 50 SMA or an old resistance, and it closes above
    that level. Old resistance = a resistance level known at the swing low that
    price closed above before the swing high. **Pullback volume = average volume
    from the day after the swing high to the day before the trigger candle**,
    below the 20-day average before the trigger day. Bullish engulfing: a rising
    candle whose body covers the previous falling candle's body.
12. Range bounce: low within 1% of support; RSI below 45 and above the previous day's.
13. Doji: body at most 10% of the range. Inside bar: high below and low above
    the previous candle's. Neither is a trigger, even if it is also a hammer;
    the next candle is judged on its own.
14. Chart level: breakout = the broken resistance; pullback and range bounce =
    the lower of the level and the trigger candle's low. These stops apply to
    this logic only; the simple rules keep theirs.
15. **The next resistance is the nearest above the trigger price** (a level or
    a double top). If it is below the highest allowed buy price, or less than
    2R above it, skip. R = highest allowed buy price − stop. None above: passes.
    The target stays at 2R from the fill.
16. Round numbers: if a multiple of ₹50 lies at or within 0.5% below the stop,
    the stop moves one tick below it. **Quantity is sized from the final stop**,
    after the ATR and round-number steps, and the highest allowed buy price.
17. Double top: two confirmed 3-candle swing highs within 1% with a swing low
    between, in the last 120 days, not closed above since the second top. Its
    level is the higher top.
18. Shooting star: upper wick at least 2× the body, lower wick at most the
    body. It or a bearish engulfing within 1% of a resistance, in the 5 days up
    to the signal day, blocks the buy.
19. Held-share warnings and recorded-only patterns are left to stage 3.
20. Extra exit (comparison): sell at the next open after a close below the most
    recent confirmed swing low that was higher than the one before it.
21. **Live timing uses completed 15-minute and 1-hour candles only.** After a
    15-minute candle closes above the trigger, the buy is at the next
    15-minute open, which must be no more than 0.4% above the trigger and
    above the day's VWAP and the CPR top. The latest confirmed 1-hour swing low
    (3 candles each side) must be unbroken by any later 1-hour low. If a candle
    fails, later ones may pass until the 3-day trigger expires. **Cancel if the
    stop is reached first.** VWAP is built from 15-minute candles, so it is an
    approximation. CPR: pivot = (H + L + C) ÷ 3 of the previous day,
    BC = (H + L) ÷ 2, TC = 2 × pivot − BC, top = the higher of TC and BC.
22. The report counts the first failing check per signal (a funnel) and keeps
    every check's pass or fail on every signal.

**Readings made while building, beyond the list**

- A "signal" for the funnel is any day on which a setup's trigger candle and
  place exist (a close above resistance, or a hammer or bullish engulfing at a
  pullback level or support), before the situation is checked.
- "Loss limits have room" is applied where trades are taken, by the portfolio
  step, and reported there.
- In the daily-entry comparison, every setup of this logic is cancelled if the
  stop is reached before the trigger, as rule 21 says for the intraday version.
- On the day of an intraday entry, the stop and target are checked on the
  15-minute candles after the buy; later days use daily candles as before.
- 15-minute history is downloaded for the development period only
  (2016-01-01 to 2022-12-31), so the untouched period is not read.
- **Angel One's 15-minute history starts on 2016-10-03**, not 2016-01-01 as
  its docs say. The main version's period stays 2016–2022 as recorded; signals
  from January to September 2016 have no intraday data and fail as missing data.
- **Angel One adjusts daily and 15-minute history differently** for corporate
  actions (TATASTEEL on 2017-06-30: 15-minute prices exactly 10× the daily;
  ITC 1.37×; RELIANCE 1.10×). Each day's 15-minute candles are rescaled onto
  the daily candle by the median of the open, high and low ratios. A day whose
  three ratios differ by more than 1% counts as missing. Coverage after this,
  Oct 2016–2022: 98.3% of daily candles; SHRIRAMFIN only 29%.
- The first 15-minute download met a new reply, AB1021 "Too many requests",
  sent with HTTP 200 rather than 403. The client now retries it like a 403.

## 2026-12-24 · Stage 2: data and backtest (to review)

**Your rulings**

- **Watchlist:** today's Nifty 50, from the niftyindices.com CSV saved as
  `config/nifty50.csv`. Every report on real data says this causes
  survivorship bias and makes results look better.
- **Money per trade:** ₹50,000, a placeholder for the backtest only. It
  replaces the ₹5,000 below for now. `money_per_trade_is_placeholder = true`
  until you set the real amount, which must happen before any real trade.
- **Data storage:** not yet confirmed with Angel One, so data stays on this
  computer only: `data/market.sqlite`, git-ignored, folder 0700, file 0600.
  `python -m tradeguide.data delete` removes it. Reports go to `reports/`,
  also git-ignored.
- **Practice signals:** none are logged on live data until you confirm.
  Stage 2 logs no signals at all.
- **DDPI and GTT:** not needed for stage 2. Not confirmed.
- **Secrets:** read from `config/secrets.toml`, which must be chmod 600.
  Never printed, logged or put in an error message.

**SmartAPI facts** (official docs at smartapi.angelone.in/docs, read 2026-12-24)

- Login: `loginByPassword` with client code, PIN and TOTP. The session lasts
  until 12 midnight.
- History: `getCandleData`, interval `ONE_DAY`, at most 2000 days a request.
  NSE equity daily history goes back to 1990. The FAQ says it is not adjusted
  for corporate actions. **The data says otherwise, with a lag:** on 2026-12-24
  RELIANCE's 2017 bonus and HDFCBANK's 2019 split were already adjusted (prices
  and volumes), but TECHM's 1:1 bonus of 2026-11-30 was not. Adjusted prices
  are off the ₹0.05 grid, for example RELIANCE at 365.26 in 2017.
- Rate limits: `getCandleData` 2 a second, 40 a minute, 2000 an hour; login
  and logout 1 a second. Over the limit returns 403.
- Nifty 50 index candles: NSE token 99926000, volume 0.
- GTT exists for DELIVERY orders; with the new static-IP API keys, GTT
  create, modify and cancel must come from the registered IP. Not used.
- The docs say nothing about storing data obtained through the API.

**Readings made while building** (each is a setting or a small piece of code)

- **Periods.** Download from 2011-01-01 so levels and indicators are ready.
  Development period 2012-01-01 to 2022-12-31, which includes the falls of
  2015–16, 2018, 2020 and 2022. Untouched period from 2023-01-01. The
  development run never reads a candle from the untouched period.
- **Final test runs once.** `--final` records its fingerprint in
  `reports/final-test.json` and refuses to run again without `--again`.
- **Pass test.** On the untouched period, for each rule alone: at least 100
  trades, a profit after all costs, and a worst fall within your limit.
  **The worst-fall limit (`backtest.max_drawdown`) is not set, so no rule can
  pass until you choose it.**
- **Each rule is judged alone** with its own loss limits; "both together" is
  shown for information.
- **Exits.** Gap past the stop or target: sell at the open. A day reaching
  both: the stop. Time limit: sell at the close of the 10th trading day after
  the buy day. The stop can trigger on the buy day itself.
- **Slippage.** 0.1% worse on every fill, then rounded to the tick against you.
- **Order within a day.** Exits first, then new buys in order of signal date,
  then symbol. One open trade per share.
- **"Today's losses"** for the daily limit are the losses of trades closed
  that day; gains don't offset them.
- **Total stop in the backtest.** When net losses since the last pause reach
  ₹2,000, buying stops for the rest of that day, the pause is listed in the
  report, and the backtest carries on next day as if reviewed.
- **Small data slips.** A high just below the body or a low just above it, by
  at most 0.1% of the price, is moved onto the body and listed in the report.
  First seen: SBILIFE 2023-03-03, open 1100.15, low 1100.20. Bigger
  mismatches still leave the share out.
- **One fetch at a time.** A lock file stops a second fetch; two at once broke
  the rate limit on the first real download (13 shares got 403). After a 403
  the client now waits 2, 5, 15, 30 and 65 seconds before giving up, so a
  per-minute limit always clears.
- **Corporate actions.** An open more than 25% from the previous close is
  checked. A gap matching a usual split or bonus ratio (within 4%) is
  adjusted and listed for you to check. `config/corporate_actions.csv`
  overrides (factor 1 = a real move). Anything else leaves the share out of
  the backtest until the file explains it. Smaller events such as demergers
  are not detected. Dividends are not counted.
- **The development run undoes adjustments dated after it**, so its prices
  are as traded then and no untouched-period event leaks in.
- **Charges** from angelone.in/pricing on 2026-12-24. NSE's own page could
  not be read to cross-check. The ₹0-brokerage offer for new accounts is
  ignored. Exchange rounding to the rupee is not copied.
- **Tick size.** Today's tick from Angel One's instrument list is used for all
  history; NSE's tick sizes have changed over the years.
- **Today's candle** is used only after 16:00 India time.
- **Login headers.** The docs require local IP, public IP and MAC address
  headers. The app sends the local IP for both IPs rather than asking a third
  party for the public one. If Angel One refuses that, this needs revisiting.
- **Index comparison.** The Nifty 50 price index, bought at the first open of
  the period and held. It leaves out dividends.

## 2026-12-23 · Money per trade

₹5,000. It can only reduce a quantity, never raise it.

At this amount the money limit, not the ₹500 risk budget, sets the quantity for
almost every large share. A ₹1,500 share gets at most 3 shares, so the loss at
the stop is usually well under ₹500.

## 2026-12-23 · Stage 1 rule readings (approved)

1. **Touch.** A swing high (high above the highs of the days either side) for
   resistance, a swing low for support. A swing counts only after the next day's
   candle has closed, and must be confirmed before the signal day. All touches
   in a level are within 1% of one another. The level sits at the highest touch
   (resistance) or the lowest touch (support).
2. **Which level a breakout crosses.** One that yesterday closed at or below and
   today closed above. A level is rejected only if price closed beyond it since
   its first touch; closes beyond it earlier in the 40-day window don't matter.
3. **Buy trigger.** The candle's high; the buy fires when price goes above it.
   Backtest: if the day opens above the trigger by no more than 0.4%, fill at the
   open. If it opens more than 0.4% above, skip that day.
4. **Hammer stop.** 0.1% below the hammer's low. All prices are rounded to the
   share's tick size.
5. **Volume average.** The 20 days before the breakout day. RSI and the 10-day
   average include the breakout day.
6. **Trigger validity.** The 3 trading days after the signal candle.
7. **Daily limit reached.** Block the trade and say why; don't shrink it to fit.
8. **Money per trade.** Only ever reduces quantity.

## 2026-12-23 · Correction to the spec: risk sizing

Quantity = ₹500 ÷ (highest allowed buy price − stop), rounded down. The highest
allowed buy price is trigger + 0.4%, rounded down to the tick. The planned loss
at the stop then never exceeds ₹500 whatever the fill. The target is 2× the risk
measured from the actual fill price.

The spec's example still holds as the formula: 520 and 512 give 62 shares. With
a trigger of 520 the highest buy price is 522.05, which gives 49 shares.

## 2026-12-23 · Smaller choices made while building stage 1 (to review)

These follow from the rulings above but were not asked about directly.

- **Tick rounding direction.** Stops round down, the highest buy price rounds
  down, targets round up (so the reward is never under 2× the risk).
- **Intraday trigger fill.** When a day crosses the trigger after opening below
  it, the backtest fills at the trigger plus one tick, the first price above it.
- **Live price.** The first price above the trigger each day decides, as in the
  backtest: within 0.4% → buy; beyond → skip the rest of that day.
- **Hammer stop-first in the backtest.** Opens at or below the stop → cancelled.
  Falls to the stop without reaching the trigger → cancelled. Reaches both in one
  day (order unknown) → treated as bought then stopped out the same day, the
  worse case. Breakouts are not cancelled by the stop, as in the spec.
- **Several levels.** A breakout uses the highest resistance below its close.
  A hammer uses the support closest to its low. Touches that all fall inside a
  wider level count as that one level.
- **Hammer with no range.** A candle whose high equals its low is not a hammer.
- **RSI.** Wilder's method, seeded with the simple average of the first 14
  changes. 100 with no losses, 50 with no movement at all. The backtest and the
  live app must start it from the same history to agree.
- **Daily limit arithmetic.** Today's losses + risk on open trades + the new
  trade's planned loss must be at most ₹1,000. Exactly ₹1,000 is allowed.
- **Total stop.** Paused when cumulative loss reaches ₹2,000 (≥, not >).
- **Tick size.** ₹0.05 for the sample data. Stage 2 reads each share's tick size
  from Angel One's instrument list instead.
