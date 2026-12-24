# Personal trading guide: build specification

Dec 23, 2026 · Kuldeep

> Changes agreed after this was written are in [decisions.md](decisions.md). Where the two differ, decisions.md wins.

## Goal and limits

Build a personal app that tells a beginner when to buy, sell or do nothing, with a plain reason and a known risk for every trade. The user places every order by hand in Angel One.

- **Market:** large NSE shares, delivery trades held for days to weeks, signals from daily candles.
- **Out of scope:** F&O, intraday scalping, automatic orders, reading or scraping the screen, sharing signals with others.
- **No profit promise:** the app follows tested rules and limits losses. A signal can be wrong.
- **Rules decide, AI explains:** fixed code produces every price and quantity. AI text never changes them.
- **"Don't trade"** is a normal, expected result.

The screen design has a detailed screen and a simple view. All its names, prices and records are made up.

## Web app or Chrome extension

Build an app that runs on your own computer and opens in the browser. Do not start with a Chrome extension.

| Need | Local app | Chrome extension |
|---|---|---|
| Keep the Angel One login secrets | In a local backend, outside web pages | Inside the browser, harder to protect |
| Watch live prices all day | Runs as long as the computer is on | Chrome can stop its background process |
| Backtests and price history | Python and a local database | Poor fit |
| Sit beside Angel One | A narrow browser window | Side panel, its main advantage |

An extension is mainly useful for reading or changing web pages, which this app does not do. A small one can be added later to show the simple view in Chrome's side panel.

## Architecture and data

Prices flow into fixed rules, and only you place orders:
Angel One SmartAPI (prices and history) → Data service (checks for stale prices) → Local database (candles and journal).
Data service → Rule and risk engine (same code as the backtest) → Explanation (words only, no numbers set) → App screen (one instruction at a time) → You, in Angel One (place and cancel orders).

- **Stack:** Python backend, SQLite database, a simple web screen served only on the local computer.
- **Data:** Angel One SmartAPI for daily history and live prices. Log in daily with TOTP.
- **Static IP:** needed for API order execution, which this app does not do.
- **Secrets:** API key, client code, PIN and TOTP secret stay in a local file that is never committed or logged.
- **Holdings:** read them from the API where possible, and let the user correct them.
- **Terms:** confirm with Angel One that storing data and logging practice signals are allowed. Both are unverified.

## Trading rules and risk

These are untested starting values. Keep each one in a settings file and let the backtest judge them. Patterns are detected on completed daily candles; the buy happens only if a later live price reaches the trigger.

| Item | Breakout | Hammer at support |
|---|---|---|
| Level | Resistance touched at least 2 times in 40 days, within 1% | Support touched at least 2 times in 40 days, within 1% |
| Pattern | Close above resistance | Lower wick at least 2× body, upper wick no larger than body |
| Filters | Volume ≥ 1.5× 20-day average, RSI(14) < 70, close above 10-day average | Low within 1% of support |
| Buy trigger | Above the breakout candle's high | Above the hammer's high |
| Skip if | Price is over 0.4% above the trigger | Same, or price hits the stop first |
| Stop-loss | Below resistance by 1.5% | Just below the hammer's low |
| Target | 2× the risk | 2× the risk |
| Time limit | Exit after 10 trading days | Exit after 10 trading days |

A trigger stays valid for 3 trading days.

**Risk limits**

- **Quantity:** ₹500 ÷ (entry − stop), rounded down. Entry 520 and stop 512 gives 62 shares.
- **Daily limit:** ₹1,000, counting today's losses plus the risk on all open trades.
- **Total stop:** pause everything at ₹2,000 cumulative loss until reviewed.
- **Money per trade:** capped by a setting the user chooses. No borrowed money.
- **Automatic pause:** stop a rule whose live results fall clearly below its backtest.

**Stop-loss orders:** trades last several days, so a one-day order is not enough. Use a good-till-triggered (GTT) order if Angel One supports it for the share. A price gap can still cause a larger loss than planned.

## Situation-based decision logic

The stock's situation decides which tools apply. All of this is untested: the backtest must pass it before it shows a signal.

Checks in order. Stop at the first failure. Missing data counts as a failure.

1. **Safety:** prices are fresh, loss limits have room, no results announcement within 10 trading days, no RBI policy decision within 2.
2. **Market:** Nifty 50 is above its 200-day average.
3. **Situation:** classify the stock (first table).
4. **Setup and confirmation:** only those allowed for that situation (second table).
5. **Levels:** stop at the chart level minus 0.5 × ATR(14). Skip if the next resistance is less than 2R away. Keep the stop off round numbers (00 or 50).
6. **Entry timing:** all the live checks below.

| Situation | How to detect it (completed candles) | Buys allowed |
|---|---|---|
| Downtrend | Lower swing highs and lows, or close below the 200-day average | None |
| Uptrend | Weekly close above a rising 30-week average, 20 EMA > 50 SMA > 200 SMA, higher swing highs and lows, ADX ≥ 25 | Breakout, pullback |
| Range | ADX below 20, support and resistance each touched twice | Bounce at support |
| Unclear | Anything else | None |

Check Downtrend first. A swing high or low is the extreme of the 3 candles on each side, so it is known only 3 days later.

| Setup | Where and trigger | Confirmation, all required |
|---|---|---|
| Breakout | Close above resistance; buy above that candle's high | Volume ≥ 1.5× 20-day average, RSI 50–70, MACD above its signal line, Bollinger squeeze in the last 10 days |
| Pullback | 20 EMA, 50 SMA or old resistance, within a 38.2–61.8% retracement; hammer or bullish engulfing | Pullback volume below 20-day average, RSI 40–60 |
| Range bounce | At range support; hammer or bullish engulfing | RSI below 45 and rising |

A squeeze means Bollinger width in the lowest 20% of the last 120 days. An inside bar or doji is not a trigger: wait for the next candle.

**Live checks before showing a buy**

- The last 15-minute candle closed above the trigger.
- Price is above the day's VWAP and above the top of the CPR.
- The 1-hour chart's latest swing low is unbroken.
- Bid-ask spread is 0.10% or less.
- Price is no more than 0.4% above the trigger.

**Chart patterns and trendlines**

- A double top counts as resistance in the 2R check.
- A shooting star or bearish engulfing at resistance blocks a new buy.
- On a held share, show a warning for a break of a trendline through 3 swing lows, a head-and-shoulders or a rising wedge.
- Flags, pennants, triangles and cup-and-handle are recorded only, until each has an exact definition.

**Exits:** stop, target or 10-day limit. Test one more: exit after a close below the last higher swing low.

**Testing this logic**

- Every number goes in the settings file. Record pass or fail for every check on every signal.
- Report how many signals each check rejects, and compare with the two simple rules.
- Use the development period only. Expect few trades; under 100 does not pass.
- Intraday history and past event dates are needed to test timing and event blocks. Say what is available; do not assume.
- The user supplies results and RBI dates in a file unless a reliable source is confirmed.

## Screens and behaviour

The simple view is the daily screen; the detailed screen is for checking why.

**Simple view** (about 420 px wide, beside Angel One)

- One instruction at a time, one main button, and a "Why?" section. Sells come before buys.
- **Sell:** cancel the stop-loss or GTT order, then sell.
- **Buy:** buy with a limit order, then place the stop-loss at once. Skipping is allowed.
- **Otherwise:** "Nothing to do now", plus the stocks being watched.
- Before "I bought it", confirm price, quantity, stop-loss and loss limit.

**Detailed screen**

- Watchlist and candle chart with support, resistance, entry, stop and target.
- Pattern name, rules checked, what would prove it wrong, and past record.
- Upcoming setups with their trigger prices. These are not predictions.
- Journal of every signal, including skipped ones, with results after charges.

**Safety behaviour**

- No price update for 60 seconds in market hours: show "Wait. Don't trade." and hide buy signals.
- Sound and desktop alert for stop, target, time limit and new trigger.
- If the app's holdings differ from Angel One's, ask the user before giving advice.
- Show the data time and "sample data" or "live" on every screen.

## Backtest

A rule is allowed to show signals only after it passes on price history it was not tuned on.

- Use several years of daily data, including falling markets. Keep the latest part untouched for one final test.
- Use only information available at that moment. No look-ahead.
- Include brokerage, STT, exchange and SEBI fees, GST, stamp duty, depository charges and 0.1% slippage each side.
- If one day touches both stop and target, count the stop. If price gaps past the stop, fill at the open.
- Note that testing only today's large companies makes results look better than they were.

**Pass:** at least 100 trades, profit after all costs on the untouched data, and a worst fall you can accept. Also report the result of simply holding a Nifty 50 index fund.

If no rule passes, the app shows no buy signals. A machine-learning score may be tried later, and kept only if it beats the plain rules on unseen data.

## Build stages and acceptance checks

Build in this order and finish each check before starting the next.

| Stage | Build | Done when |
|---|---|---|
| 1 | Indicators, two patterns, risk sizing, on sample data | Unit tests pass, including the 62-share example |
| 2 | Backtest with costs, then real Angel One history | Report is repeatable and shows pass or fail per rule |
| 3 | Simple view and detailed screen | Buy, skip, sell and stale-data paths work by clicking through |
| 4 | Live prices, alerts, journal | Prices match Angel One for 2 weeks; disconnecting triggers the warning |
| 5 | Real trades, 1 share each | Many trades reviewed against the backtest |
| 6 | Weekly review, news warnings, more patterns | Added only after stage 5 is stable |

## Instructions for the coding agent

1. Read this whole document, then propose the folder structure and stage 1 plan before writing code.
2. Build one stage at a time. Show the test results at the end of each.
3. Check current SmartAPI documentation for endpoints, history limits, rate limits and GTT support. Do not rely on memory.
4. Write no code that places, changes or cancels orders.
5. Never ask for the PIN, TOTP secret or API key in chat. Read them from a local file and provide an empty example file.
6. Use one rule engine for both backtest and live signals.
7. Start with explanations from fixed text templates. An AI model is optional later and receives no login secrets.
8. Where a rule here is unclear, ask. Do not invent performance figures.

## Questions the user must settle

- [ ] Which large shares go on the watchlist?
- [x] Are ₹500 per trade, ₹1,000 per day and ₹2,000 total right for your capital? (Kept; money per trade set to ₹5,000.)
- [ ] Does Angel One allow storing its data and logging practice signals?
- [ ] Is DDPI or another authorisation needed for sell and GTT orders?
