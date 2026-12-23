# Decisions

Rulings on points the spec left open, and changes to it. Newest first. Every
number named here lives in `config/settings.toml`.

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
