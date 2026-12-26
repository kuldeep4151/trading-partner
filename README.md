# Trading guide

A personal app that says when to buy, sell or do nothing in large NSE shares,
with a plain reason and a known risk for every trade. You place every order
yourself in Angel One. **The app never places, changes or cancels orders.**

Rules decide. Nothing here promises a profit, a setup can fail, and "don't
trade" is a normal result.

- Build spec: [docs/spec.md](docs/spec.md)
- Rulings and changes to the spec: [docs/decisions.md](docs/decisions.md)

## Status

**Stage 1 of 6 done:** indicators, the breakout and hammer-at-support patterns,
risk sizing and entry rules, on made-up sample data.

**Stage 2 of 6 done:** Angel One history download, local storage, split and
bonus adjustment, and a backtest with charges, slippage and loss limits that
shows pass or fail per rule. On real history for 2012–2022 neither rule makes a
profit after costs, so neither may show buy signals. The final test on the
untouched period has not been run.

**Stage 3 of 6 built:** the simple view and the detailed screen, on this
computer only. With your data they say "Nothing to do now" until a rule passes
its final test; the sample session lets you click through every path.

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

Open http://127.0.0.1:8420. The top bar switches between three screens:

- **Today** (`/`): the one instruction to act on now, your holdings with where
  the price sits between stop and target, upcoming setups and the watchlist. In
  a narrow window (about 420 px, beside Angel One) it becomes a single column
  with the instruction first. "I bought it" and "I sold it" open a form that
  checks the price and quantity against the rules before recording.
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

The final test on the untouched period (`--final`) runs once. A rule passes
only with at least 100 trades, a profit after all costs, and a worst fall within
`backtest.max_drawdown_pct` (1%) of the most money it had in trades at once.

## Layout

| Path | What it holds |
|---|---|
| `config/settings.toml` | Every rule and risk number. Change values here, never in code. |
| `config/secrets.example.toml` | Empty login template. Copy to `secrets.toml` (git-ignored) when stage 2 needs it. |
| `src/tradeguide/indicators.py` | Moving average, RSI(14), average volume |
| `src/tradeguide/levels.py` | Support and resistance from swing touches |
| `src/tradeguide/patterns.py` | Breakout and hammer at support, with every rule checked |
| `src/tradeguide/risk.py` | Tick rounding, quantity, target, daily and total limits |
| `src/tradeguide/engine.py` | The one rule engine shared by backtest and live |
| `src/tradeguide/situation.py` | Situation-based logic: classify the stock, find setups, run every check in order |
| `src/tradeguide/candles.py` | Loading and checking daily candles |
| `src/tradeguide/demo.py` | Prints what the rules find in the sample data |
| `src/tradeguide/data/` | SmartAPI login and candles, instrument list, watchlist, SQLite store, split and bonus adjustment |
| `src/tradeguide/backtest/` | Charges, trade simulation, loss limits, summary figures, the report |
| `src/tradeguide/web/` | The screens: advice order, journal, prices and staleness, text templates, local server, static pages |
| `config/corporate_actions.csv` | Your corrections for splits, bonuses and other price gaps |
| `sample_data/` | Made-up candles from `scripts/make_sample_data.py` |
| `tests/` | Unit tests |
