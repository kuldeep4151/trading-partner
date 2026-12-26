# Machine learning: pre-registered plan

Status: **stage 1 ran on 2026-12-25 and both main models failed, so both parts
were dropped, as this plan requires.** The leftover code was removed on
2026-12-26 at your instruction. The plan is kept unchanged below as the record
of what was registered; the results are in [decisions.md](decisions.md).

Status before that: **pre-registered 2026-12-25, before any machine-learning code was
written or run.** Your approval: the plan of 2026-12-25 (ML stock picking for
momentum, an ML filter on swing signals, proof by a forward paper test,
scikit-learn allowed). Every number here goes into `config/settings.toml`
sections `[ml_momentum]` and `[ml_swing]` exactly as written.

## Limits that do not change

- A model may only **skip** a buy that a rule proposed. It never adds a buy,
  sells, changes a price, quantity or stop, or changes how much is invested.
- No order code. Nothing leaves this computer. No language model.
- The 2023–2026 period is not used to judge anything. Stage 1 uses the
  development period (2012–2022) only; stage 2 judges on data after it starts.
- Library: scikit-learn **1.10.0**, pinned. Random seed **0** everywhere.
- Only the **main model** of each part can pass. The comparison model is
  reported, never promoted, so picking the luckier of two is not possible.

## Part 1: ML stock picking for momentum D

**Decision days:** the month-ends of the momentum backtest (`backtest/momentum.py`),
point-in-time Nifty 50 members, prices as known before 2023-01-01.

**Features** for each member on decision day t, from closes and volumes up to
day t (trading days, not calendar days):

| Name | Definition |
| --- | --- |
| ret_21 | close[t] / close[t−21] − 1 |
| ret_63 | close[t] / close[t−63] − 1 |
| ret_126 | close[t] / close[t−126] − 1 |
| d_score | D's score: `momentum.score(..., steady=True)` (252-day return skipping the last 21, ÷ daily volatility) |
| near_high | `momentum.high_score` (close ÷ highest close of 252 days) |
| vol_126 | standard deviation of the last 126 daily returns × √252 |
| max_rise_21 | largest single daily return of the last 21 days |
| volume_ratio | mean volume of the last 20 days ÷ mean volume of the last 120 days |
| vs_200 | close[t] ÷ mean close of the last 200 days − 1 |
| beta_252 | covariance of the last 252 daily returns with the Nifty 50's ÷ the Nifty 50's variance |
| index_above_200 | 1 if the Nifty 50 closes above its 200-day average, else 0 (same for all members) |
| index_vol_126 | the Nifty 50's 126-day volatility × √252 (same for all members) |

The ten share features are turned into percentile ranks among that day's
members (rank ÷ count, ties averaged). The two index features stay as they
are. A member missing any share feature is **not scored and cannot be
skipped**.

**Target:** the member's return from the open of the day after decision day t
to the open of the day after the next decision day (the way D trades), as a
percentile rank among members with both opens. Missing: left out of training.

**Training:** at decision month k, every earlier month j whose target is
already known on day t_k, which is every j ≤ k − 2 (month k − 1's target needs
the open after day t_k). At least **36** such months, so the first decision
with a model is about early 2015. Refitted at every decision month.

**Models** (inputs standardised with a `StandardScaler` fitted on the training
rows only):

- **Main: `Ridge(alpha=1.0)`.**
- Comparison: `HistGradientBoostingRegressor(max_depth=3, learning_rate=0.05,
  max_iter=200, min_samples_leaf=50, l2_regularization=1.0, random_state=0)`.

**Skip rule:** a member is skipped when its prediction is below the 1/3
quantile of that month's predictions (`numpy.quantile(predictions, 1/3)`).

**How it changes D** (with the 25% risk pause, the main version): D's sells,
its volatility scaling, trims and top-ups are unchanged. Buys: walk down D's
own ranking from the top, at most to D's exit rank (20), taking members that
are not held and not skipped, until the free slots are filled. Slots left over
stay in cash. With no model (before the first model month), D is unchanged.

**Information coefficient (IC):** each decision month, the Spearman rank
correlation between the predictions and the realised targets of scored
members. Mean IC and its t-statistic (mean ÷ (standard deviation ÷ √months)).

## Part 2: ML filter on swing signals

**Signals:** the breakout and hammer signals of the development backtest
(`python -m tradeguide.backtest`, rules unchanged, revisions off), with their
simulated trades after all charges and slippage.

**Features** on the signal day t, from that share's candles up to day t and the
Nifty 50's closes up to that date:

| Name | Definition |
| --- | --- |
| rsi | RSI(14) |
| volume_ratio | volume[t] ÷ mean volume of the 20 days before |
| level_distance | (close[t] − the signal's level) ÷ ATR(14) |
| atr_pct | ATR(14) ÷ close[t] |
| stop_distance | (trigger − stop) ÷ trigger |
| vs_10, vs_50, vs_200 | close[t] ÷ its 10-, 50-, 200-day average − 1 |
| uptrend, range, downtrend | 1 if `situation.classify` gives that label, else 0 (unclear = all 0) |
| index_above_200 | 1 if the Nifty 50 closes above its 200-day average |
| index_ret_20 | the Nifty 50's 20-day return |
| ret_20 | the share's 20-day return |
| signals_that_day | how many breakout and hammer signals the watchlist made that day |
| breakout | 1 for a breakout, 0 for a hammer |

**Target:** 1 if the trade's net result after all charges and slippage is above
₹0, else 0. Signals that never became trades are not used for training.

**Walk-forward:** test years **2016 to 2022**, one at a time. For test year Y,
train on trades from signals in 2012 onward whose exit date is before 1 January
Y (at least **100** trades, else nothing is skipped that year). Each model is
fitted once per test year.

**Models** (inputs standardised on the training rows only):

- **Main: `LogisticRegression(C=1.0, max_iter=1000)`** (L2).
- Comparison: `HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05,
  max_iter=200, min_samples_leaf=50, l2_regularization=1.0, random_state=0)`.

**Skip rule:** skip a signal when its predicted chance of a profit is below the
share of profitable trades in that year's training rows.

The allowed signals then go through the existing backtest unchanged
(`run_backtest` with its `allow` filter, the same loss limits and portfolio
rules), from 2016-01-01 to the end of the development period.

## Stage 1 pass marks (development walk-forward, on the months and years each model never trained on)

**Momentum (main model only), all needed:**

1. Mean IC above 0 with a t-statistic of at least 2.
2. After tax, D with ML ends with more than plain D (with the pause) from the
   same first day.
3. Worst fall no worse than plain D's, and no worse than the index fund's.
4. At least 36 monthly returns and 50 completed trades.
5. After tax, more than the index fund on the same money.

**Swing (main model only), per rule (breakout, hammer, both), all needed:**

1. At least 100 trades kept.
2. Net profit after all costs above ₹0.
3. The existing worst-fall check (`pass_checks`, against the index fund).
4. More net profit than the plain rule over the same years.

Every report also shows the plain rule, the comparison model, a Nifty 50 index
fund on the same money and months after costs and tax, not trading (₹0), and a
deflated Sharpe ratio (report only; trial count from `docs/research-log.md`).

A part whose main model fails is **dropped**: no forward test, no screen.

## Stage 2: forward paper test (only for a part that passed stage 1)

- Trained on all history up to its start, 2023–2026 included (training only).
- Starts at the first month-end after it is registered; target 2027-01-29.
- Refitted at each decision on data up to that day; predictions frozen and
  recorded. Frozen candles as in `paper.py`. Its own folder and fingerprint
  (ML settings, feature list, model code, scikit-learn version).
- **Momentum verdict at 36 monthly returns:** D's final-test pass rule, plus
  more after tax than paper D, plus more after tax than the index fund.
- **Swing verdict at 100 forward trades kept:** the stage 1 swing marks.
- **Early stop (can only stop, never pass):** after 24 forward months, if the
  mean IC is below 0 and D with ML trails paper D, the momentum test fails.

## What counts as a new test

Changing any feature, model setting, threshold or rule above after seeing a
result makes it a new test. It is logged in `docs/research-log.md` and judged
only on data from that day on.
