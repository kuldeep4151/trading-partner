# Trading guide

[![tests](https://github.com/kuldeep4151/trading-partner/actions/workflows/tests.yml/badge.svg)](https://github.com/kuldeep4151/trading-partner/actions/workflows/tests.yml)

A personal app that says when to buy, sell or do nothing in large NSE shares,
with a plain reason and a known risk for every trade. You place every order
yourself in Angel One. **The app never places, changes or cancels orders.**

Rules decide. Nothing here promises a profit, a setup can fail, and "don't
trade" is a normal result.

- Build spec: [docs/spec.md](docs/spec.md)
- Rulings and changes to the spec: [docs/decisions.md](docs/decisions.md)

![The Today screen with a sample buy signal](docs/images/today.png)

*The Today screen in the sample session: made-up prices, labelled as such.*

## Status

- **Stage 1 of 6 done:** indicators, the breakout and hammer-at-support
  patterns, risk sizing and entry rules, on made-up sample data.
- **Stage 2 of 6 done:** Angel One history download, local storage, split and
  bonus adjustment, and backtests with charges, slippage, tax and loss limits
  that show pass or fail per rule.
- **Stage 3 of 6 built:** the screens, on this computer only. It counts as done
  once you have clicked through the buy, skip, sell and stale-data paths.
- **Your plan and guardrails built:** a monthly SIP into a Nifty 50 index fund
  as the default answer, an emergency-fund check, a cap on trading money, a
  check for any trade idea, and a pause after losses until you review them.
- **Lessons and the monthly review built:** twelve short lessons linked from
  every screen, and a month-by-month review of what you did against what the
  rules said, after charges, beside the Nifty 50.

No rule has passed its tests, so with real data the app says "Nothing to do
now". In every test, holding a Nifty 50 index fund did better after costs and
tax. Stage 4 (live prices) waits until a rule passes.

## Results

Every rule was fixed in writing before it was run
([decisions.md](docs/decisions.md)), and costs, slippage and tax are included.

| What was tested | Period | Result |
| --- | --- | --- |
| Breakout and hammer at support, as specified | 2012–2022 | Lost money after costs: breakout −₹56,926 on 558 trades, hammer −₹52,670 on 368 |
| Three revisions of both rules | 2012–2022 | None passed |
| Situation-based logic | 2016–2022 | 2 trades; at least 100 are needed |
| Momentum D, monthly | 2012–2022 | +10.7% a year after tax, against the index fund's +11.0%; worst fall 23.5% against 38.5% |
| Momentum D, the one final test | 2023–2026 | **Failed**: worst fall 18.1% against the index fund's 15.8%; ₹6,41,002 after tax against ₹6,99,331 |
| Machine learning that may only skip a rule's buys | 2015–2022 (walk-forward) | **Failed**: the momentum model's skill was too weak (t-statistic 1.89, needs 2) and it ended below plain D; the swing filter still lost money on every rule |
| Momentum D, forward paper test | From 2026-12-31 | Running; judged after 36 monthly returns, in early 2030 ([paper-test.md](docs/paper-test.md)) |

Considered and dropped before any code ran: intraday trading.

## Setup

```sh
cd ~/trading-guide
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

## Run

```sh
.venv/bin/pytest                                  # unit tests
.venv/bin/python -m tradeguide.demo               # scan the sample data and print the setups
.venv/bin/python -m tradeguide.backtest --sample  # backtest the sample data
```

## The screens (stage 3)

```sh
.venv/bin/python -m tradeguide.web --sample   # made-up data with controls to try buy, skip, sell and stale data
.venv/bin/python -m tradeguide.web            # your data
```

Open http://127.0.0.1:8420. The top bar switches between seven screens:

- **Today** (`/`): the one instruction to act on now (including your monthly
  SIP when it is due), your holdings with where the price sits between stop
  and target, a "Before you trade" card with your limits, upcoming setups and
  the watchlist. In a narrow window (about 420 px, beside Angel One) it becomes
  a single column with the instruction first. "I bought it", "I sold it" and
  "I invested it" open a form that checks what you enter before recording.
- **Plan** (`/plan`): your emergency fund against 6 months of expenses, your
  monthly SIP and its record, your trading money cap, and what to look for in
  an index fund. Your figures are kept in `data/plan.sqlite`, never in the
  project's files.
- **Check a trade** (`/check`): for any trade idea that is not on the Today
  screen. Every check is shown with its reason, and the verdict is "Don't
  trade" or "Within your limits, but no tested rule supports it". It never says
  "buy". A trade you place anyway can be recorded, so the limits count it.
- **Review** (`/review`): one month at a time: your SIP, the trades you closed
  and how each ended, the charges, the Nifty 50 on the same money over the same
  days, and what the rules said against what you did. No score.
- **Learn** (`/learn`): twelve short lessons in plain words, from "why the app
  usually says Nothing to do" to the stop-loss, charges and what "tested"
  means. Every screen links to the lesson it relates to.
- **Charts and journal** (`/detail`): a searchable watchlist, the candle chart
  with support, resistance, trigger, stop and target (point at a day, or focus
  the chart and use the arrow keys, to read its prices; the same prices are in
  a table below it), the rules checked, the past record and the journal.
- **Momentum** (`/momentum`): its status, the final test, the paper test's
  progress, the development record and the rules.

The top bar always shows LIVE or SAMPLE DATA and whether the market is open.
The screens follow your computer's light or dark setting. The server listens on
this computer only. Press Ctrl+C to stop it. Your journal is kept in
`data/journal.sqlite`; the sample session uses `data/journal-sample.sqlite`.

| Recording a buy | Charts and journal |
| --- | --- |
| ![The buy confirmation form](docs/images/confirm-buy.png) | ![The candle chart with levels and a day's prices](docs/images/charts.png) |
| **Momentum, in dark mode** | **Today, at phone width** |
| ![The momentum page: final test failed, paper test waiting](docs/images/momentum-dark.png) | ![The Today screen in a narrow window](docs/images/today-phone.png) |

The buy form checks the price and quantity against the rules as you type, and
says the app cannot place orders. The screenshots use the sample session's
made-up prices; the momentum page shows only the test results above.

## Real Angel One history (stage 2)

1. Download the Nifty 50 list (CSV) from niftyindices.com and save it as
   `config/nifty50.csv`.
2. Copy `config/secrets.example.toml` to `config/secrets.toml`, fill it in
   yourself, then `chmod 600 config/secrets.toml`. Never paste these values
   anywhere else.
3. Run:

```sh
.venv/bin/python -m tradeguide.data fetch     # download missing daily candles (a minute or two)
.venv/bin/python -m tradeguide.data status    # what is stored
.venv/bin/python -m tradeguide.backtest       # development period report, in reports/
.venv/bin/python -m tradeguide.data delete    # remove all stored Angel One data
.venv/bin/python -m tradeguide.data delete --plan   # remove your plan's figures and SIP records
```

Development studies (never the untouched period):

```sh
.venv/bin/python -m tradeguide.backtest.study         # where the simple rules lose; trend filter; index fund after tax
.venv/bin/python -m tradeguide.data fetch-intraday    # 15-minute candles, 2016–2022 only
.venv/bin/python -m tradeguide.backtest.situation     # situation-based logic: funnel, every check, comparisons
.venv/bin/python -m tradeguide.data fetch --former-members   # past Nifty 50 members, 2011–2022 only
.venv/bin/python -m tradeguide.backtest.momentum      # monthly momentum on the Nifty 50 as it stood each month
```

Event dates for the situation logic go in `config/events/` once a source is
agreed. Until both files exist, situation results are labelled provisional.

- `results.csv`: `symbol,date`, one row per results announcement (board meeting date)
- `rbi.csv`: `date,scheduled,label,source,blocks_signals_before`, one row per RBI policy decision

Momentum (monthly, development period; see docs/research-proposal.md):

```sh
.venv/bin/python -m tradeguide.backtest.momentum                 # variants A–F, pass-rule preview, membership checks
# The one final test of D, only when you decide. First fetch former members' prices for 2023 onward:
.venv/bin/python -m tradeguide.data fetch --former-members --for-final-test
.venv/bin/python -m tradeguide.backtest.momentum --final --allow-gap HDFC
```

The screens show momentum on its own page, http://127.0.0.1:8420/momentum, with
no instructions until D has passed its final test and its capital is set.

**D failed its final test (2023–2026).** It is now in a forward paper test
from 2026-12-31 (docs/paper-test.md): no real money, judged after 36 monthly
returns. After each month-end, and whenever you like:

```sh
.venv/bin/python -m tradeguide.paper update    # fetches new daily candles, records the decision, reports
```

Keep `config/nifty50.csv` current: NSE changes the index each March and
September, and each decision uses the list as it stands that day.

The update is scheduled on this Mac every weekday at 17:00 (a launch agent; if
the Mac is asleep, it runs on waking). You get a notification only when a
monthly decision is recorded or an update fails; the log is
`data/paper/update.log`.

```sh
.venv/bin/python scripts/schedule_paper.py status    # or install / remove
```

The final test on the untouched period (`--final`) ran once, on 2026-12-24, and
is not run again. A swing rule passes only with at least 100 trades, a profit
after all costs, and a worst fall no worse than the Nifty 50 index fund's over
the same period (`backtest.max_drawdown_vs_index`). Momentum needs 36 monthly
returns and 50 completed trades instead of 100 trades.

## Layout

| Path | What it holds |
|---|---|
| `config/settings.toml` | Every rule and risk number. Change values here, never in code. |
| `config/secrets.example.toml` | Empty login template. Copy to `secrets.toml` (git-ignored) when stage 2 needs it. |
| `src/tradeguide/indicators.py` | Moving average, RSI(14), average volume |
| `src/tradeguide/levels.py` | Support and resistance from swing touches |
| `src/tradeguide/patterns.py` | Breakout and hammer at support, with every rule checked |
| `src/tradeguide/risk.py` | Tick rounding, quantity, target, daily and total limits |
| `src/tradeguide/invest.py` | Your plan: emergency fund, SIP schedule, trading money cap |
| `src/tradeguide/guard.py` | The checks for a trade idea, and the plan's blocks on the app's own buys |
| `src/tradeguide/review.py` | The monthly review, worked out from the journal and your plan |
| `src/tradeguide/web/lessons.py` | The lessons, as fixed text with their sources |
| `src/tradeguide/engine.py` | The one rule engine shared by backtest and live |
| `src/tradeguide/situation.py` | Situation-based logic: classify the stock, find setups, run every check in order |
| `src/tradeguide/candles.py` | Loading and checking daily candles |
| `src/tradeguide/demo.py` | Prints what the rules find in the sample data |
| `src/tradeguide/data/` | SmartAPI login and candles, instrument list, watchlist, SQLite store, split and bonus adjustment |
| `src/tradeguide/backtest/` | Charges, trade simulation, loss limits, summary figures, the report |
| `src/tradeguide/web/` | The screens: advice order, journal, your plan's storage, prices and staleness, text templates, local server, static pages |
| `config/corporate_actions.csv` | Your corrections for splits, bonuses and other price gaps |
| `sample_data/` | Made-up candles from `scripts/make_sample_data.py` |
| `tests/` | Unit tests, run on every push by `.github/workflows/tests.yml` |
| `docs/images/` | Screenshots of the screens, from the sample session |
