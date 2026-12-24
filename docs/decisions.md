# Decisions

Rulings on points the spec left open, and changes to it. Newest first. Every
number named here lives in `config/settings.toml`.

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
