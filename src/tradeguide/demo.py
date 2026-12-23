"""Scan the sample data and print what the rules find.

    python -m tradeguide.demo

Everything here is made-up sample data, not real shares or prices.
"""

from __future__ import annotations

from .candles import load_csv
from .engine import scan_history
from .risk import rupees
from .settings import PROJECT_ROOT, load_settings

SAMPLE_DIR = PROJECT_ROOT / "sample_data"


def main() -> int:
    settings = load_settings()
    print("SAMPLE DATA: made-up prices, not real shares.")
    print("Setups are rule results, not predictions. A setup can fail. No orders are ever placed.")
    print(
        f"Risk per trade {rupees(settings.risk.risk_per_trade)} · "
        f"money per trade {rupees(settings.risk.money_per_trade)} · "
        f"daily limit {rupees(settings.risk.daily_loss_limit)}"
    )
    for path in sorted(SAMPLE_DIR.glob("*.csv")):
        candles = load_csv(path)
        signals = scan_history(candles, settings, path.stem)
        passed = [s for s in signals if s.ok]
        print(
            f"\n{path.stem}: data up to {candles['date'].iloc[-1].date()}, {len(candles)} days. "
            f"{len(passed)} setups passed every rule; {len(signals) - len(passed)} near misses."
        )
        for s in passed:
            print(
                f"  {s.signal_date.date()}  {s.pattern:<8}  trigger {rupees(s.trigger)} · highest buy "
                f"{rupees(s.max_buy)} · stop {rupees(s.stop)} · {s.quantity} shares · "
                f"planned loss {rupees(s.planned_loss)}"
            )
            for check in s.checks:
                print(f"      {'pass' if check.passed else 'FAIL'}  {check.name}: {check.detail}")
            print(f"      Wrong if: {s.disproved_if}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
