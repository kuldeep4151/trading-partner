# Paper test: momentum D, forward from 2026-12-31

Status: **pre-registered 2026-12-24, before any paper-trading code was
written.** No real money. The app gives no real instructions from this test.

## Why

Every rule has now been judged on all the data that exists, and none passed:
the swing rules lost money, and momentum D failed its one final test on
2023–2026 (worst fall 18.1% against the index fund's 15.8%). Changing D and
testing it again on the same years would be tuning to the test. The only clean
test left is data that does not exist yet.

## What is tracked

| Item | Rule |
| --- | --- |
| Main strategy | Momentum D with the 25% risk pause, exactly as committed (`config/settings.toml` [momentum]) |
| Comparison | Momentum F with the pause, and a Nifty 50 index fund (0.22% fee) |
| Paper money | ₹5,00,000 each |
| First decision | The last trading day of December 2026 (2026-12-31); first paper trades at the next day's open |
| Prices | Daily candles from Angel One, frozen as first seen, so later re-adjustments can't rewrite the test |
| Members | Recorded at each decision from `config/nifty50.csv` as it stands then. Keep that file current: NSE changes the index each March and September |
| Costs and tax | As in the backtests: Angel One charges, 0.1% slippage, today's tax rules |

## When it is judged

The same pass rule as the final test, once there are at least 36 monthly
returns (early 2030): at least 50 completed trades, a profit after all costs,
and a worst fall no worse than the index fund's over the same months. The
result after tax beside the index fund is reported too.

## What would invalidate it

- Any change to the [momentum], [costs], [tax] or [benchmark] settings. The
  paper test records a fingerprint of them and stops if they change.
- Editing the frozen prices or recorded member lists in `data/paper/`.

Until it passes, the answer stays: no rule has beaten a Nifty 50 index fund
after costs and tax.
